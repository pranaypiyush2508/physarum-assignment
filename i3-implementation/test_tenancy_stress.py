from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from tenancy import Conflict, ModelResult, QuotaExceeded, TenantLimits, TenantPlatform


class TenantStressTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "stress.sqlite3"
        self.now = 120
        self.limits = TenantLimits(3, 24, 2, 30, 6_000)
        self.platform = self.open_platform()

    def open_platform(self):
        return TenantPlatform(self.path, global_tasks=12, tasks_per_user=2, clock=lambda: self.now)

    def provision(self, tenant):
        self.platform.provision(tenant, self.limits, ["owner", f"{tenant}-owner"])

    def test_eight_tenants_drain_192_tasks_with_concurrent_replays(self):
        tenants = [f"team-{i}" for i in range(8)]
        for tenant in tenants:
            self.provision(tenant)
        tasks = [(tenant, f"{tenant}-owner", f"task-{i}") for i in range(24) for tenant in tenants]
        observed = set()
        with ThreadPoolExecutor(max_workers=24) as workers:
            def submit(task):
                self.platform.submit_task(*task, "synthetic work")

            def settle(lease):
                return self.platform.settle_task(lease, cost_micros=7, tokens=3, worker_ms=9)

            list(workers.map(submit, tasks * 3))
            while len(observed) < len(tasks):
                leases = [lease for lease in workers.map(lambda _: self.platform.pick_task(), range(24)) if lease]
                self.assertTrue(leases, "A queued task must remain dispatchable")
                self.assertLessEqual(len(leases), 12)
                for tenant in tenants:
                    self.assertLessEqual(sum(lease.tenant == tenant for lease in leases), 2)
                dispatched = {(lease.tenant, lease.task_id) for lease in leases}
                self.assertEqual(len(dispatched), len(leases))
                self.assertTrue(dispatched.isdisjoint(observed))
                observed.update(dispatched)
                self.assertEqual(sum(workers.map(settle, leases * 3)), len(leases))
        self.assertEqual(observed, {(tenant, task_id) for tenant, _, task_id in tasks})
        for tenant in tenants:
            self.assertEqual(self.platform.spend(tenant, "owner"),
                             {"events": 24, "cost_micros": 168, "tokens": 72, "worker_ms": 216})

    def test_model_burst_is_bounded_independently_for_each_tenant(self):
        for tenant in ("a", "b", "c", "d"):
            self.provision(tenant)
        attempts = [(tenant, f"attempt-{i}") for i in range(32) for tenant in ("a", "b", "c", "d")]

        def reserve(request):
            tenant, attempt_id = request
            try:
                booked = self.platform.reserve_model_attempt(tenant, "owner", "request", attempt_id, "fake", 100)
            except QuotaExceeded:
                return None
            return request if booked else None

        with ThreadPoolExecutor(max_workers=24) as workers:
            accepted = [result for result in workers.map(reserve, attempts) if result is not None]
        self.assertEqual(len(accepted), 8)
        for tenant in ("a", "b", "c", "d"):
            self.assertEqual(sum(team == tenant for team, _ in accepted), 2)
        for tenant, attempt_id in accepted:
            self.platform.settle_model_attempt(tenant, attempt_id, actual_tokens=100, cost_micros=42)
        for tenant in ("a", "b", "c", "d"):
            self.assertEqual(self.platform.spend(tenant, "owner")["cost_micros"], 84)

    def test_ambiguous_provider_failure_keeps_hold_across_restart(self):
        self.provision("a")
        self.provision("b")
        provider = Mock(side_effect=TimeoutError("unknown provider outcome"))
        with self.assertRaises(TimeoutError):
            self.platform.invoke_model("a", "owner", "req", "one", "fake", 6000, provider)
        self.platform = self.open_platform()
        with self.assertRaises(Conflict):
            self.platform.invoke_model("a", "owner", "req", "one", "fake", 6000, provider)
        with self.assertRaises(QuotaExceeded):
            self.platform.invoke_model("a", "owner", "req", "two", "fake", 1, provider)
        provider.assert_called_once()
        healthy = Mock(return_value=ModelResult("ok", 1, 4))
        self.assertEqual(self.platform.invoke_model("b", "owner", "req", "one", "fake", 1, healthy), "ok")
        self.assertEqual(self.platform.spend("a", "owner")["events"], 0)
        self.assertTrue(self.platform.settle_model_attempt("a", "one", actual_tokens=90, cost_micros=4))
        self.assertEqual(self.platform.spend("a", "owner")["events"], 1)

    def test_bad_usage_cannot_settle_or_free_an_in_flight_attempt(self):
        self.provision("a")
        self.platform.reserve_model_attempt("a", "owner", "req", "one", "fake", 6000)
        for bad_usage in (-1, 1.25, True, "1", None):
            with self.subTest(value=bad_usage), self.assertRaises(ValueError):
                self.platform.settle_model_attempt("a", "one", actual_tokens=bad_usage, cost_micros=1)
        self.assertEqual(self.platform.spend("a", "owner")["events"], 0)
        with self.assertRaises(QuotaExceeded):
            self.platform.reserve_model_attempt("a", "owner", "req", "two", "fake", 1)
        self.assertTrue(self.platform.settle_model_attempt("a", "one", actual_tokens=1, cost_micros=1))

    def test_null_and_blank_ids_cannot_bypass_session_and_attempt_identity(self):
        self.provision("a")
        for missing in (None, "", "  "):
            with self.subTest(identifier=missing):
                with self.assertRaises(ValueError):
                    self.platform.put_session("a", "owner", missing, "secret")
                with self.assertRaises(ValueError):
                    self.platform.reserve_model_attempt("a", "owner", "req", missing, "fake", 1)

    def test_meter_totals_remain_exact_beyond_sqlite_integer_sum(self):
        self.provision("a")
        peak = (1 << 63) - 1
        for attempt in ("one", "two"):
            self.platform.reserve_model_attempt("a", "owner", "req", attempt, "fake", 1)
            self.platform.settle_model_attempt("a", attempt, actual_tokens=1, cost_micros=peak)
        self.assertEqual(self.platform.spend("a", "owner")["cost_micros"], peak * 2)

    def test_provider_usage_above_reservation_is_counted_and_throttles_next_call(self):
        self.provision("a")
        for attempt in ("one", "two"):
            self.platform.reserve_model_attempt("a", "owner", "req", attempt, "fake", 1)
        peak = (1 << 63) - 1
        for attempt in ("one", "two"):
            self.platform.settle_model_attempt("a", attempt, actual_tokens=peak, cost_micros=0)
        self.assertEqual(self.platform.spend("a", "owner")["tokens"], peak * 2)
        with self.assertRaises(QuotaExceeded):
            self.platform.reserve_model_attempt("a", "owner", "req", "three", "fake", 1)

    def test_invalid_worker_settlement_keeps_its_slot_and_writes_no_charge(self):
        self.platform.provision("a", TenantLimits(1, 2, 1, 1, 10), ["owner"])
        self.platform.submit_task("a", "owner", "one", "work")
        lease = self.platform.pick_task()
        self.platform.submit_task("a", "owner", "two", "work")
        with self.assertRaises(ValueError):
            self.platform.settle_task(lease, cost_micros="0", tokens=0, worker_ms=0)
        self.assertIsNone(self.platform.pick_task())
        self.assertEqual(self.platform.spend("a", "owner")["events"], 0)
        self.assertTrue(self.platform.settle_task(lease, cost_micros=1, tokens=0, worker_ms=1))
        self.assertEqual(self.platform.pick_task().task_id, "two")

    def test_one_second_before_rate_window_expires_is_still_throttled(self):
        self.platform.provision("a", TenantLimits(1, 1, 1, 1, 10), ["owner"])
        self.platform.reserve_model_attempt("a", "owner", "req", "one", "fake", 10)
        self.platform.settle_model_attempt("a", "one", actual_tokens=10, cost_micros=0)
        self.now += 59
        with self.assertRaises(QuotaExceeded):
            self.platform.reserve_model_attempt("a", "owner", "req", "two", "fake", 10)
        self.now += 1
        self.assertTrue(self.platform.reserve_model_attempt("a", "owner", "req", "two", "fake", 10))
