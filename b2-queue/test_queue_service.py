import os
import random
import threading
import unittest
import uuid
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from urllib.parse import urlsplit

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from queue_service import (
    Attempt,
    DispatchRejected,
    DispatchUncertain,
    IdempotencyConflict,
    Queue,
)


class QueueTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        endpoint = os.environ.get("B2_DYNAMODB_ENDPOINT", "http://127.0.0.1:18191")
        address = urlsplit(endpoint)
        if address.scheme != "http" or address.hostname != "127.0.0.1" or address.username:
            raise ValueError("Synthetic tests require a loopback HTTP DynamoDB Local endpoint")
        cls.client = boto3.client(
            "dynamodb", endpoint_url=endpoint, region_name="us-east-1",
            aws_access_key_id="local", aws_secret_access_key="local",
            config=Config(max_pool_connections=32, connect_timeout=2, read_timeout=5),
        )

    @classmethod
    def tearDownClass(cls):
        cls.client.close()

    def setUp(self):
        table = "b2-queue-test-" + uuid.uuid4().hex
        self.client.create_table(
            TableName=table, BillingMode="PAY_PER_REQUEST",
            AttributeDefinitions=[
                {"AttributeName": "pk", "AttributeType": "S"},
                {"AttributeName": "sk", "AttributeType": "S"},
            ],
            KeySchema=[
                {"AttributeName": "pk", "KeyType": "HASH"},
                {"AttributeName": "sk", "KeyType": "RANGE"},
            ],
        )
        self.addCleanup(self.client.delete_table, TableName=table)
        self.now = 100
        self.queue = Queue(
            self.client, table, user_limit=2, team_limits={"red": 2, "blue": 1},
            start_timeout=10, clock=lambda: self.now,
        )
        self.sent = []

    def submit(self, user, key, team="red"):
        return self.queue.submit(user, team, key, {"description": key})

    def sweep(self):
        self.queue.sweep(self.sent.append)

    def parallel(self, calls):
        with ThreadPoolExecutor(max_workers=16) as pool:
            return list(pool.map(lambda call: call(), calls))

    def test_concurrent_submissions_share_one_task_and_conflicts_reject(self):
        task_ids = self.parallel([lambda: self.submit("alice", "same")] * 48)
        self.assertEqual(len(set(task_ids)), 1)
        with self.assertRaises(IdempotencyConflict):
            self.queue.submit("alice", "red", "same", {"description": "other"})
        self.assertNotEqual(self.submit("bob", "same"), task_ids[0])
        self.assertEqual(self.queue.task(self.submit("alice", "next"))["sequence"], 2)

    def test_distinct_concurrent_submissions_allocate_gap_free_sequences(self):
        ids = self.parallel([
            (lambda index=index: self.submit("alice", f"task-{index}"))
            for index in range(40)
        ])
        self.assertEqual(len(set(ids)), 40)
        sequences = [int(self.queue.task(task_id)["sequence"]) for task_id in ids]
        self.assertEqual(sorted(sequences), list(range(1, 41)))

    def test_sweepers_and_workers_race_on_one_generation(self):
        task_id = self.submit("alice", "task")
        lock = threading.Lock()

        def record(attempt):
            with lock:
                self.sent.append(attempt)

        self.parallel([lambda: self.queue.sweep(record)] * 24)
        self.assertEqual(self.sent, [Attempt(task_id, 1)])
        results = self.parallel([lambda: self.queue.start(self.sent[0])] * 24)
        self.assertEqual(results.count(True), 1)
        finishes = self.parallel([
            lambda: self.queue.finish(self.sent[0], succeeded=True)
        ] * 24)
        self.assertEqual(finishes.count(True), 1)

    def test_ordered_starts_slots_and_independent_team_progress(self):
        a1, a2, a3 = [self.submit("alice", str(i)) for i in range(3)]
        b1 = self.submit("bob", "one", "blue")
        self.sweep()
        self.assertCountEqual(self.sent, [Attempt(a1, 1), Attempt(b1, 1)])
        self.sweep()
        self.assertEqual(len(self.sent), 2)
        self.assertTrue(self.queue.start(Attempt(a1, 1)))
        self.assertTrue(self.queue.start(Attempt(b1, 1)))
        self.sweep()
        self.assertEqual(self.sent[-1], Attempt(a2, 1))
        self.assertTrue(self.queue.start(Attempt(a2, 1)))
        self.sweep()
        self.assertEqual(len(self.sent), 3)
        self.assertTrue(self.queue.finish(Attempt(a2, 1), succeeded=True))
        self.sweep()
        self.assertEqual(self.sent[-1], Attempt(a3, 1))
        self.assertEqual(self.queue.task(a1)["status"], "RUNNING")

    def test_team_slot_transactions_hold_under_competing_sweepers(self):
        red = [self.submit(f"red-{i}", "one") for i in range(9)]
        blue = self.submit("blue", "one", "blue")
        self.parallel([self.sweep] * 12)
        self.assertEqual(sum(attempt.task_id in red for attempt in self.sent), 2)
        self.assertEqual(self.sent.count(Attempt(blue, 1)), 1)
        first = next(attempt for attempt in self.sent if attempt.task_id in red)
        self.assertTrue(self.queue.start(first))
        self.assertTrue(self.queue.finish(first, succeeded=False))
        self.sweep()
        self.assertEqual(sum(attempt.task_id in red for attempt in self.sent), 3)

    def test_definite_failure_releases_slots_and_manual_replay_joins_tail(self):
        bad = self.submit("alice", "bad")
        good = self.submit("alice", "good")

        def reject(attempt):
            self.sent.append(attempt)
            raise DispatchRejected("invalid worker configuration")

        self.queue.sweep(reject)
        self.assertEqual(self.queue.task(bad)["status"], "FAILED")
        self.assertEqual(self.queue.task(bad)["failure_reason"], "invalid worker configuration")
        self.sweep()
        self.assertEqual(self.sent, [Attempt(bad, 1), Attempt(good, 1)])
        replay_results = self.parallel([
            lambda: self.queue.replay(Attempt(bad, 1), operator="operator")
        ] * 16)
        self.assertEqual(replay_results.count(True), 1)
        self.assertEqual(self.queue.task(bad)["sequence"], 3)
        failure = self.queue._get(self.queue._job("alice", 1))
        self.assertEqual(failure["failure_reason"], "invalid worker configuration")
        self.assertTrue(self.queue.start(Attempt(good, 1)))
        self.sweep()
        self.assertEqual(self.sent[-1], Attempt(bad, 2))
        self.assertFalse(self.queue.start(Attempt(bad, 1)))
        self.assertTrue(self.queue.start(Attempt(bad, 2)))
        self.assertFalse(self.queue.finish(Attempt(bad, 1), succeeded=True))

    def test_accepted_invoke_with_lost_response_can_acknowledge(self):
        task_id = self.submit("alice", "task")

        def lose_response(attempt):
            self.sent.append(attempt)
            raise DispatchUncertain("invoke response was lost")

        self.queue.sweep(lose_response)
        self.assertEqual(self.sent, [Attempt(task_id, 1)])
        self.now += 9
        self.sweep()
        self.assertTrue(self.queue.start(self.sent[0]))
        self.now += 1
        self.sweep()
        self.assertEqual(self.queue.task(task_id)["status"], "RUNNING")
        self.assertEqual(len(self.sent), 1)

    def test_crash_after_claim_times_out_without_automatic_replay(self):
        first = self.submit("alice", "first")
        next_task = self.submit("alice", "next")

        def crash(_attempt):
            raise RuntimeError("dispatcher exited before invoking")

        with self.assertRaisesRegex(RuntimeError, "exited before invoking"):
            self.queue.sweep(crash)
        self.assertEqual(self.queue.task(first)["status"], "DISPATCHING")
        self.now += 10
        self.assertFalse(self.queue.start(Attempt(first, 1)))
        self.sweep()
        self.assertEqual(self.queue.task(first)["status"], "FAILED")
        self.assertEqual(self.queue.task(first)["failure_reason"], "startup acknowledgement timed out")
        self.sweep()
        self.assertEqual(self.sent, [Attempt(next_task, 1)])

    def test_definite_rejection_remains_fail_fast_under_transaction_conflict(self):
        task_id = self.submit("alice", "task")
        commit = self.client.transact_write_items
        injected = False

        def conflict_once(**kwargs):
            nonlocal injected
            failure_write = any(
                ":phase" in item.get("Update", {}).get("ExpressionAttributeValues", {})
                for item in kwargs["TransactItems"]
            )
            if failure_write and not injected:
                injected = True
                raise ClientError({"Error": {"Code": "TransactionConflictException"}}, "TransactWriteItems")
            return commit(**kwargs)

        def reject(_attempt):
            raise DispatchRejected("invalid dispatch")

        with patch.object(self.client, "transact_write_items", side_effect=conflict_once):
            self.queue.sweep(reject)
        self.assertTrue(injected)
        self.assertEqual(self.queue.task(task_id)["status"], "FAILED")
        self.assertEqual(self.queue.task(task_id)["failure_reason"], "invalid dispatch")

    def test_deadline_boundary_releases_slots_once_under_competing_workers(self):
        task_id = self.submit("alice", "first")
        following = self.submit("alice", "second")
        self.sweep()
        old_attempt = Attempt(task_id, 1)
        self.now += 10
        self.parallel([self.sweep, lambda: self.assertFalse(self.queue.start(old_attempt))] * 8)
        self.assertEqual(self.queue.task(task_id)["status"], "FAILED")
        # A later sweep may already have claimed the next head. The old
        # generation must not have reserved an additional slot.
        self.sweep()
        self.assertCountEqual(self.sent, [old_attempt, Attempt(following, 1)])
        self.assertEqual(self.queue._get(self.queue._user("alice"))["active_count"], 1)
        self.assertEqual(self.queue._get(self.queue._team("red"))["active_count"], 1)

    def test_worker_state_transactions_retry_conflict_without_redispatch(self):
        task_id = self.submit("alice", "task")
        self.sweep()
        attempt = Attempt(task_id, 1)
        commit = self.client.transact_write_items
        pending = {"SET #status = :running REMOVE deadline", "SET #status = :terminal"}

        def conflict_once(**kwargs):
            expressions = {
                action.get("Update", {}).get("UpdateExpression") for action in kwargs["TransactItems"]
            }
            blocked = expressions & pending
            if blocked:
                pending.difference_update(blocked)
                raise ClientError({"Error": {"Code": "TransactionConflictException"}}, "TransactWriteItems")
            return commit(**kwargs)

        with patch.object(self.client, "transact_write_items", side_effect=conflict_once):
            self.assertTrue(self.queue.start(attempt))
            self.assertTrue(self.queue.finish(attempt, succeeded=True))
        self.assertFalse(pending)
        self.sweep()
        self.assertEqual(self.sent, [attempt])
        self.assertEqual(self.queue.task(task_id)["status"], "COMPLETED")
        self.assertEqual(self.queue._get(self.queue._user("alice"))["active_count"], 0)
        self.assertEqual(self.queue._get(self.queue._team("red"))["active_count"], 0)

    def test_mixed_team_stress_with_duplicates_timeouts_and_replays(self):
        rng = random.Random(29049)
        users = {f"user-{i}": ("red" if i % 2 == 0 else "blue") for i in range(12)}
        submissions = [(user, str(i), team) for user, team in users.items() for i in range(6)]
        duplicate_submissions = submissions + submissions
        rng.shuffle(duplicate_submissions)
        ids = self.parallel([
            lambda request=request: self.submit(*request) for request in duplicate_submissions
        ])
        tasks = dict(zip(duplicate_submissions, ids, strict=True))
        self.assertEqual(len(set(ids)), len(submissions))
        for request, task_id in zip(duplicate_submissions, ids, strict=True):
            self.assertEqual(task_id, tasks[request])

        scenario = {tasks[request]: int(request[1]) for request in submissions}
        dispatched = Counter()
        started = defaultdict(list)
        active = []
        replayed = set()
        pending = []
        lock = threading.Lock()

        def deliver(attempt):
            with lock:
                dispatched[attempt] += 1
                pending.append(attempt)
            test_case = scenario[attempt.task_id]
            if attempt.generation == 1 and test_case == 0:
                raise DispatchRejected("synthetic rejection")
            if attempt.generation == 1 and test_case == 1:
                raise DispatchUncertain("synthetic lost response")

        for round_number in range(160):
            pending.clear()
            self.parallel([lambda: self.queue.sweep(deliver)] * 4)
            for attempt in pending:
                if attempt.generation == 1 and scenario[attempt.task_id] in {0, 2}:
                    continue  # Rejected at invoke or intentionally never acknowledged.
                acknowledgements = self.parallel([lambda attempt=attempt: self.queue.start(attempt)] * 2)
                self.assertEqual(acknowledgements.count(True), 1)
                item = self.queue.task(attempt.task_id)
                started[item["user"]].append(item["sequence"])
                active.append(attempt)

            unfinished = []
            for attempt in active:
                if round_number % 3 == 0 or rng.random() < 0.25:
                    self.assertTrue(self.queue.finish(attempt, succeeded=True))
                    self.assertFalse(self.queue.finish(attempt, succeeded=True))
                else:
                    unfinished.append(attempt)
            active = unfinished

            states = [self.queue.task(task_id) for task_id in tasks.values()]
            reserved = [task for task in states if task["status"] in {"DISPATCHING", "RUNNING"}]
            for user in users:
                count = self.queue._get(self.queue._user(user))["active_count"]
                self.assertEqual(count, sum(task["user"] == user for task in reserved))
                self.assertLessEqual(count, self.queue.user_limit)
            for team, limit in self.queue.team_limits.items():
                count = self.queue._get(self.queue._team(team)).get("active_count", 0)
                self.assertEqual(count, sum(task["team"] == team for task in reserved))
                self.assertLessEqual(count, limit)
            for task in states:
                if task["status"] == "FAILED":
                    stale = Attempt(task["task_id"], int(task["generation"]))
                    self.assertTrue(self.queue.replay(stale, operator="stress-test"))
                    self.assertFalse(self.queue.start(stale))
                    replayed.add(stale)
            if all(task["status"] == "COMPLETED" for task in states):
                break
            self.now += 11
        else:
            self.fail("Mixed workload did not drain in 160 sweeps")

        self.assertEqual(len(replayed), 24)
        self.assertEqual(len(dispatched), 96)
        self.assertEqual(set(dispatched.values()), {1})
        self.assertEqual(set(started), set(users))
        for sequences in started.values():
            self.assertEqual(len(sequences), 6)
            self.assertEqual(sequences, sorted(set(sequences)))


if __name__ == "__main__":
    unittest.main()
