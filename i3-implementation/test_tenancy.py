from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import Mock

from tenancy import Conflict, Forbidden, ModelResult, NotFound, QuotaExceeded, TenantLimits, TenantPlatform


class TenantPlatformTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "tenants.sqlite3"
        self.now = 100
        self.platform = self.open_platform()
        limits = TenantLimits(1, 2, 1, 2, 100)
        self.platform.provision("alpha", limits, ["shared", "alice"])
        self.platform.provision("beta", limits, ["shared", "bob"])

    def open_platform(self):
        return TenantPlatform(self.path, global_tasks=2, tasks_per_user=1, clock=lambda: self.now)

    def submit(self, tenant, user, task_id):
        self.platform.submit_task(tenant, user, task_id, f"payload {task_id}")

    def settle(self, lease, cost=5_000_000):
        return self.platform.settle_task(lease, cost_micros=cost, tokens=15, worker_ms=40)

    def reserve(self, tenant, user, attempt, tokens=50):
        return self.platform.reserve_model_attempt(tenant, user, "request", attempt, "test-model", tokens)

    def race(self, callback):
        barrier = Barrier(8)

        def compete(index):
            barrier.wait(timeout=5)
            return callback(index)

        with ThreadPoolExecutor(max_workers=8) as workers:
            return list(workers.map(compete, range(8)))

    def test_exhausted_task_quota_keeps_other_team_available(self):
        self.submit("alpha", "alice", "first")
        self.assertEqual(self.platform.pick_task().task_id, "first")
        self.submit("alpha", "shared", "blocked")
        self.submit("beta", "bob", "available")
        self.assertEqual(self.platform.pick_task().task_id, "available")
        self.assertEqual(self.platform.get_task("alpha", "shared", "blocked")["state"], "queued")
        self.assertIsNone(self.platform.pick_task())

    def test_queue_is_bounded_and_idempotent_per_team(self):
        self.submit("alpha", "shared", "one")
        self.submit("alpha", "shared", "two")
        self.assertEqual(self.platform.submit_task("alpha", "shared", "one", "payload one"), "queued")
        with self.assertRaises(Conflict):
            self.platform.submit_task("alpha", "shared", "one", "changed")
        with self.assertRaises(QuotaExceeded):
            self.submit("alpha", "alice", "three")
        self.submit("beta", "bob", "three")

    def test_dispatch_rotates_teams_and_keeps_fifo_within_team(self):
        self.submit("alpha", "alice", "a1")
        self.submit("alpha", "alice", "a2")
        self.submit("beta", "bob", "b1")
        leases = []
        for _ in range(3):
            lease = self.platform.pick_task()
            leases.append(lease.task_id)
            self.settle(lease)
        self.assertEqual(leases, ["a1", "b1", "a2"])

    def test_user_ceiling_spans_both_teams(self):
        self.submit("alpha", "shared", "occupied")
        self.submit("beta", "shared", "waiting")
        lease = self.platform.pick_task()
        self.assertIsNone(self.platform.pick_task())
        self.settle(lease)
        self.assertEqual(self.platform.pick_task().task_id, "waiting")

    def test_concurrent_workers_dispatch_each_task_once(self):
        self.submit("alpha", "alice", "same")
        self.submit("beta", "bob", "same")
        leases = [lease for lease in self.race(lambda _: self.platform.pick_task()) if lease]
        self.assertCountEqual([(lease.tenant, lease.task_id) for lease in leases],
                              [("alpha", "same"), ("beta", "same")])

    def test_deployment_cap_blocks_third_team_until_slot_releases(self):
        self.platform.provision("gamma", TenantLimits(1, 2, 1, 2, 100), ["carol"])
        self.submit("alpha", "alice", "first")
        self.submit("beta", "bob", "second")
        self.submit("gamma", "carol", "third")
        first = self.platform.pick_task()
        self.assertEqual(self.platform.pick_task().task_id, "second")
        self.assertIsNone(self.platform.pick_task())
        self.settle(first)
        self.assertEqual(self.platform.pick_task().task_id, "third")

    def test_concurrent_task_replay_releases_one_slot_and_charges_one_team(self):
        self.submit("alpha", "shared", "work")
        lease = self.platform.pick_task()
        self.assertEqual(sum(self.race(lambda _: self.settle(lease))), 1)
        self.assertEqual(self.platform.spend("alpha", "shared")["cost_micros"], 5_000_000)
        self.assertEqual(self.platform.spend("beta", "shared")["cost_micros"], 0)
        self.submit("alpha", "shared", "next")
        self.assertEqual(self.platform.pick_task().task_id, "next")
        with self.assertRaises(Conflict):
            self.settle(lease, cost=7_000_000)

    def test_cancellation_and_replay_do_not_release_another_tasks_slot(self):
        self.submit("alpha", "alice", "cancel")
        lease = self.platform.pick_task()
        self.assertTrue(self.platform.settle_task(lease, cost_micros=0, tokens=0, worker_ms=10, cancelled=True))
        self.submit("alpha", "alice", "active")
        self.platform.pick_task()
        self.assertFalse(self.platform.settle_task(lease, cost_micros=0, tokens=0, worker_ms=10, cancelled=True))
        self.submit("alpha", "shared", "queued")
        self.assertIsNone(self.platform.pick_task())

    def test_task_and_session_reads_cannot_cross_tenants_or_owners(self):
        self.submit("alpha", "shared", "task")
        self.platform.put_session("alpha", "shared", "session", "alpha data")
        with self.assertRaises(Forbidden):
            self.platform.get_session("alpha", "bob", "session")
        for lookup, identifier in [(self.platform.get_task, "task"), (self.platform.get_session, "session")]:
            with self.assertRaises(NotFound):
                lookup("beta", "shared", identifier)
            with self.assertRaises(NotFound):
                lookup("alpha", "alice", identifier)
        with self.assertRaises(NotFound):
            self.platform.put_session("alpha", "alice", "session", "overwrite")
        self.platform.put_session("beta", "shared", "session", "beta data")
        self.assertEqual(self.platform.get_session("alpha", "shared", "session"), "alpha data")
        self.assertEqual(self.platform.get_session("beta", "shared", "session"), "beta data")

    def test_tenant_model_limit_returns_429_without_consuming_other_team_quota(self):
        self.assertTrue(self.reserve("alpha", "alice", "a1"))
        with self.assertRaises(QuotaExceeded) as error:
            self.reserve("alpha", "shared", "a2")
        self.assertEqual(error.exception.status, 429)
        self.assertTrue(self.reserve("beta", "bob", "b1"))

    def test_model_tokens_settle_and_request_window_resets(self):
        self.reserve("alpha", "alice", "a1", 70)
        self.platform.settle_model_attempt("alpha", "a1", actual_tokens=20, cost_micros=100)
        with self.assertRaises(QuotaExceeded):
            self.reserve("alpha", "alice", "too-many-tokens", 81)
        self.assertTrue(self.reserve("alpha", "alice", "a2", 80))
        self.platform.settle_model_attempt("alpha", "a2", actual_tokens=10, cost_micros=100)
        with self.assertRaises(QuotaExceeded):
            self.reserve("alpha", "alice", "third-request", 1)
        self.now += 60
        self.assertTrue(self.reserve("alpha", "alice", "third-request", 1))

    def test_model_gateway_does_not_send_rejected_or_replayed_attempts(self):
        provider = Mock(return_value=ModelResult("reply", 12, 100))
        invoke = self.platform.invoke_model
        self.assertEqual(invoke("alpha", "alice", "r", "a", "test-model", 40, provider), "reply")
        with self.assertRaises(Conflict):
            invoke("alpha", "alice", "r", "a", "test-model", 40, provider)
        with self.assertRaises(Forbidden):
            invoke("alpha", "bob", "r", "x", "test-model", 40, provider)
        with self.assertRaises(QuotaExceeded):
            invoke("alpha", "alice", "r", "b", "test-model", 89, provider)
        provider.assert_called_once_with("test-model", 40)
        self.assertEqual(self.platform.spend("alpha", "alice")["cost_micros"], 100)

    def test_model_forward_and_accounting_are_idempotent_under_concurrency(self):
        self.assertEqual(sum(self.race(lambda _: self.reserve("alpha", "shared", "one"))), 1)
        self.assertEqual(sum(self.race(lambda _: self.platform.settle_model_attempt(
            "alpha", "one", actual_tokens=20, cost_micros=800
        ))), 1)
        self.assertTrue(self.reserve("beta", "shared", "one"))
        self.assertTrue(self.reserve("alpha", "shared", "provider-retry"))
        self.platform.settle_model_attempt("alpha", "provider-retry", actual_tokens=10, cost_micros=200)
        self.assertEqual(self.platform.spend("alpha", "shared")["cost_micros"], 1000)
        self.assertEqual(self.platform.spend("beta", "shared")["cost_micros"], 0)
        with self.assertRaises(Conflict):
            self.platform.settle_model_attempt("alpha", "one", actual_tokens=99, cost_micros=800)

    def test_pending_model_usage_survives_restart_and_stays_reserved(self):
        self.reserve("alpha", "alice", "pending", 90)
        self.now += 120
        self.platform = self.open_platform()
        self.assertEqual(self.platform.spend("alpha", "alice")["events"], 0)
        self.assertFalse(self.reserve("alpha", "alice", "pending", 90))
        with self.assertRaises(QuotaExceeded):
            self.reserve("alpha", "alice", "new", 1)
        self.platform.settle_model_attempt("alpha", "pending", actual_tokens=15, cost_micros=250)
        self.assertTrue(self.reserve("alpha", "alice", "new", 80))


if __name__ == "__main__":
    unittest.main()
