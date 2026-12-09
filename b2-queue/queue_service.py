"""Transactional DynamoDB task admission with an injected dispatch transport."""

from __future__ import annotations

import hashlib
import json
import random
import time
import uuid
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError

_SERIALIZER = TypeSerializer()
_DESERIALIZER = TypeDeserializer()


class IdempotencyConflict(ValueError):
    """The same submission key was used for different work."""


class DispatchRejected(Exception):
    """The transport confirmed that it rejected the invocation."""


class DispatchUncertain(Exception):
    """The transport may have accepted the invocation before failing."""


@dataclass(frozen=True)
class Attempt:
    task_id: str
    generation: int


def _encode(record):
    return {key: _SERIALIZER.serialize(value) for key, value in record.items()}


def _decode(record):
    return {key: _DESERIALIZER.deserialize(value) for key, value in record.items()}


def _key(pk, sk):
    return {"pk": pk, "sk": sk}


class Queue:
    def __init__(self, client, table, *, user_limit, team_limits, start_timeout, clock):
        if min(user_limit, start_timeout, *team_limits.values()) < 1 or not team_limits:
            raise ValueError("Queue limits and startup timeout must be positive")
        self.client = client
        self.table = table
        self.user_limit = user_limit
        self.team_limits = dict(team_limits)
        self.start_timeout = start_timeout
        self.clock = clock

    def _get(self, key):
        response = self.client.get_item(
            TableName=self.table, Key=_encode(key), ConsistentRead=True
        )
        return _decode(response.get("Item", {}))

    def _put(self, item):
        return {"Put": {
            "TableName": self.table, "Item": _encode(item),
            "ConditionExpression": "attribute_not_exists(pk)",
        }}

    def _update(self, key, expression, condition, values, names=None):
        update = {
            "TableName": self.table, "Key": _encode(key),
            "UpdateExpression": expression, "ConditionExpression": condition,
            "ExpressionAttributeValues": _encode(values),
        }
        if names:
            update["ExpressionAttributeNames"] = names
        return {"Update": update}

    def _commit(self, *actions):
        try:
            self.client.transact_write_items(TransactItems=actions)
        except ClientError as error:
            if error.response["Error"]["Code"] == "TransactionCanceledException":
                reasons = error.response.get("CancellationReasons", [])
                if reasons and all(
                    reason["Code"] in {"None", "ConditionalCheckFailed", "TransactionConflict"}
                    for reason in reasons
                ):
                    return False
            if error.response["Error"]["Code"] == "TransactionConflictException":
                return False
            raise
        return True

    @staticmethod
    def _user(user):
        return _key(f"USER#{user}", "state")

    @staticmethod
    def _job(user, sequence):
        return _key(f"USER#{user}", f"job#{int(sequence):020d}")

    @staticmethod
    def _team(team):
        return _key(f"TEAM#{team}", "slots")

    @staticmethod
    def _task(task_id):
        return _key(f"TASK#{task_id}", "data")

    def task(self, task_id):
        return self._get(self._task(task_id))

    def _append(self, user, sequence):
        return self._update(
            self._user(user),
            "SET next_seq = :next, head_seq = if_not_exists(head_seq, :one), "
            "active_count = if_not_exists(active_count, :zero)",
            "next_seq = :sequence OR attribute_not_exists(next_seq)",
            {":next": sequence + 1, ":sequence": sequence, ":one": 1, ":zero": 0},
        )

    @staticmethod
    def _contention_pause(attempt):
        time.sleep(random.uniform(0, min(0.025, 0.001 * (attempt + 1))))

    def submit(self, user, team, idempotency_key, payload):
        if not user or not idempotency_key or team not in self.team_limits:
            raise ValueError("A user, configured team, and idempotency key are required")
        canonical = json.dumps(
            {"team": team, "payload": payload},
            sort_keys=True, separators=(",", ":"), allow_nan=False,
        )
        fingerprint = hashlib.sha256(canonical.encode()).hexdigest()
        key_hash = hashlib.sha256(idempotency_key.encode()).hexdigest()
        dedupe = _key(f"USER#{user}", f"request#{key_hash}")
        task_id = str(uuid.uuid4())

        for retry in range(100):
            existing = self._get(dedupe)
            if existing:
                if existing["fingerprint"] != fingerprint:
                    raise IdempotencyConflict(idempotency_key)
                return existing["task_id"]
            sequence = int(self._get(self._user(user)).get("next_seq", 1))
            if self._commit(
                self._append(user, sequence),
                self._put({**dedupe, "task_id": task_id, "fingerprint": fingerprint}),
                self._put({
                    **self._task(task_id), "task_id": task_id, "user": user, "team": team,
                    "sequence": sequence, "generation": 1, "status": "QUEUED",
                    "request_json": canonical,
                }),
                self._put({**self._job(user, sequence), "task_id": task_id, "team": team}),
            ):
                return task_id
            self._contention_pause(retry)
        raise RuntimeError("Submission contention did not clear")

    def _claim(self, task, now):
        if not task or task["status"] != "QUEUED":
            return None
        user, team = task["user"], task["team"]
        generation, sequence = int(task["generation"]), int(task["sequence"])
        if self._commit(
            self._update(
                self._user(user), "ADD active_count :one",
                "head_seq = :sequence AND active_count < :limit",
                {":one": 1, ":limit": self.user_limit, ":sequence": sequence},
            ),
            self._update(
                self._team(team), "ADD active_count :one",
                "attribute_not_exists(active_count) OR active_count < :limit",
                {":one": 1, ":limit": self.team_limits[team]},
            ),
            self._update(
                self._task(task["task_id"]), "SET #status = :dispatching, deadline = :deadline",
                "#status = :queued AND generation = :generation AND #sequence = :sequence",
                {":dispatching": "DISPATCHING", ":queued": "QUEUED", ":generation": generation,
                 ":sequence": sequence, ":deadline": now + self.start_timeout},
                {"#status": "status", "#sequence": "sequence"},
            ),
        ):
            return Attempt(task["task_id"], generation)
        return None

    def _heads(self):
        options = {
            "TableName": self.table,
            "ConsistentRead": True,
            "FilterExpression": "begins_with(pk, :users) AND sk = :state",
            "ExpressionAttributeValues": _encode({":users": "USER#", ":state": "state"}),
        }
        while True:
            page = self.client.scan(**options)
            for item in page["Items"]:
                state = _decode(item)
                user = state["pk"].removeprefix("USER#")
                outbox = self._get(self._job(user, state["head_seq"]))
                if outbox:
                    yield self.task(outbox["task_id"])
            if "LastEvaluatedKey" not in page:
                return
            options["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def sweep(self, send: Callable[[Attempt], None]):
        """Attempt each visible user head once. A transport exception is never auto-retried."""
        teams = defaultdict(deque)
        for task in self._heads():
            teams[task["team"]].append(task)
        while teams:
            for team in tuple(teams):
                self._dispatch_head(teams[team].popleft(), send)
                if not teams[team]:
                    del teams[team]

    def _dispatch_head(self, task, send):
        now = self.clock()
        if task["status"] == "DISPATCHING" and task["deadline"] <= now:
            self._fail_dispatch(
                Attempt(task["task_id"], int(task["generation"])),
                "startup acknowledgement timed out", deadline=now,
            )
            return
        attempt = self._claim(task, now)
        if attempt is None:
            return
        try:
            send(attempt)
        except DispatchRejected as error:
            self._fail_dispatch(attempt, str(error))
        except DispatchUncertain:
            # Wait for acknowledgement or the deadline to resolve ambiguity.
            pass

    def _transition(self, attempt, expected_status, actions):
        # An unrelated transaction can contend on a user or team counter.
        # Re-read the run to distinguish contention from a lost generation race.
        for retry in range(12):
            task = self.task(attempt.task_id)
            if task.get("status") != expected_status or task["generation"] != attempt.generation:
                return False
            writes = actions(task)
            if writes is None:
                return False
            if self._commit(*writes):
                return True
            self._contention_pause(retry)
        raise RuntimeError(f"Could not update {attempt.task_id} from {expected_status} under contention")

    def start(self, attempt):
        """Return true only to the worker that wins the current generation claim."""

        def actions(task):
            now = self.clock()
            if task["deadline"] <= now:
                return None
            return (
                self._update(
                    self._task(attempt.task_id), "SET #status = :running REMOVE deadline",
                    "#status = :dispatching AND generation = :generation AND deadline > :now",
                    {":running": "RUNNING", ":dispatching": "DISPATCHING",
                     ":generation": attempt.generation, ":now": now},
                    {"#status": "status"},
                ),
                self._advance(task),
            )

        return self._transition(attempt, "DISPATCHING", actions)

    def _advance(self, task, *, release=False):
        sequence = int(task["sequence"])
        expr = "SET head_seq = :next"
        condition = "head_seq = :sequence"
        values = {":next": sequence + 1, ":sequence": sequence}
        if release:
            expr += " ADD active_count :minus"
            condition += " AND active_count > :zero"
            values.update({":minus": -1, ":zero": 0})
        return self._update(self._user(task["user"]), expr, condition, values)

    def _release(self, key):
        return self._update(
            key, "ADD active_count :minus", "active_count > :zero",
            {":minus": -1, ":zero": 0},
        )

    def _fail_dispatch(self, attempt, error, *, deadline=None):
        condition = "#status = :dispatching AND generation = :generation"
        values = {
            ":failed": "FAILED", ":dispatching": "DISPATCHING", ":phase": "dispatch",
            ":generation": attempt.generation, ":error": error,
        }
        if deadline is not None:
            condition += " AND deadline <= :now"
            values[":now"] = deadline

        def actions(task):
            if deadline is not None and task["deadline"] > deadline:
                return None
            return (
                self._update(
                    self._task(attempt.task_id),
                    "SET #status = :failed, failure_phase = :phase, failure_reason = :error "
                    "REMOVE deadline",
                    condition, values, {"#status": "status"},
                ),
                self._advance(task, release=True),
                self._release(self._team(task["team"])),
                self._update(
                    self._job(task["user"], task["sequence"]),
                    "SET failure_reason = :error, failed_at = :now, failed_generation = :generation",
                    "task_id = :task AND attribute_not_exists(failed_generation)",
                    {":error": error, ":now": self.clock(),
                     ":generation": attempt.generation, ":task": attempt.task_id},
                ),
            )

        return self._transition(attempt, "DISPATCHING", actions)

    def finish(self, attempt, *, succeeded):
        def actions(task):
            return (
                self._update(
                    self._task(attempt.task_id), "SET #status = :terminal",
                    "#status = :running AND generation = :generation",
                    {":terminal": "COMPLETED" if succeeded else "FAILED",
                     ":running": "RUNNING", ":generation": attempt.generation},
                    {"#status": "status"},
                ),
                self._release(self._user(task["user"])),
                self._release(self._team(task["team"])),
            )

        return self._transition(attempt, "RUNNING", actions)

    def replay(self, attempt, *, operator):
        """Explicit, generation-CAS replay of a pre-start failure at the queue tail."""
        if not operator:
            raise ValueError("An operator identity is required")
        for retry in range(100):
            task = self.task(attempt.task_id)
            if (task.get("status") != "FAILED" or task.get("failure_phase") != "dispatch"
                    or task["generation"] != attempt.generation):
                return False
            user = task["user"]
            sequence = int(self._get(self._user(user))["next_seq"])
            if self._commit(
                self._append(user, sequence),
                self._update(
                    self._task(attempt.task_id),
                    "SET #status = :queued, generation = :next, #sequence = :sequence, "
                    "replayed_by = :operator REMOVE failure_phase, failure_reason",
                    "#status = :failed AND generation = :generation AND failure_phase = :phase",
                    {":queued": "QUEUED", ":next": attempt.generation + 1, ":sequence": sequence,
                     ":failed": "FAILED", ":generation": attempt.generation,
                     ":phase": "dispatch", ":operator": operator},
                    {"#status": "status", "#sequence": "sequence"},
                ),
                self._put({
                    **self._job(user, sequence), "task_id": attempt.task_id, "team": task["team"],
                }),
            ):
                return True
            self._contention_pause(retry)
        raise RuntimeError("Replay contention did not clear")
