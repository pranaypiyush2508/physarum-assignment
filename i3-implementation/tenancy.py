"""Local I3 control-plane implementation backed by transactional SQLite."""

from contextlib import closing, contextmanager
from dataclasses import dataclass
import sqlite3

SQLITE_INT_MAX = (1 << 63) - 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS tenant (
    id TEXT PRIMARY KEY NOT NULL,
    task_limit INTEGER NOT NULL,
    queue_limit INTEGER NOT NULL,
    chat_limit INTEGER NOT NULL,
    requests_per_minute INTEGER NOT NULL,
    tokens_per_minute INTEGER NOT NULL,
    last_dispatch INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS member (
    tenant TEXT NOT NULL REFERENCES tenant(id),
    user_id TEXT NOT NULL,
    PRIMARY KEY (tenant, user_id)
);
CREATE TABLE IF NOT EXISTS task (
    seq INTEGER PRIMARY KEY,
    tenant TEXT NOT NULL,
    id TEXT NOT NULL,
    owner TEXT NOT NULL,
    payload TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'queued' CHECK (state IN ('queued', 'running', 'done', 'cancelled')),
    UNIQUE (tenant, id),
    FOREIGN KEY (tenant, owner) REFERENCES member(tenant, user_id)
);
CREATE INDEX IF NOT EXISTS task_dispatch ON task(state, tenant, seq);
CREATE INDEX IF NOT EXISTS task_owner ON task(state, owner);
CREATE TABLE IF NOT EXISTS session (
    tenant TEXT NOT NULL,
    id TEXT NOT NULL,
    owner TEXT NOT NULL,
    content TEXT NOT NULL,
    PRIMARY KEY (tenant, id),
    FOREIGN KEY (tenant, owner) REFERENCES member(tenant, user_id)
);
CREATE TABLE IF NOT EXISTS attempt (
    tenant TEXT NOT NULL,
    id TEXT NOT NULL,
    owner TEXT NOT NULL,
    request_id TEXT NOT NULL,
    model TEXT NOT NULL,
    started_at INTEGER NOT NULL,
    reserved_tokens INTEGER NOT NULL,
    actual_tokens INTEGER,
    PRIMARY KEY (tenant, id),
    FOREIGN KEY (tenant, owner) REFERENCES member(tenant, user_id)
);
CREATE INDEX IF NOT EXISTS attempt_window ON attempt(tenant, started_at);
CREATE TABLE IF NOT EXISTS usage (
    tenant TEXT NOT NULL REFERENCES tenant(id),
    source TEXT NOT NULL,
    event_id TEXT NOT NULL,
    cost_micros INTEGER NOT NULL CHECK (cost_micros >= 0),
    tokens INTEGER NOT NULL CHECK (tokens >= 0),
    worker_ms INTEGER NOT NULL CHECK (worker_ms >= 0),
    PRIMARY KEY (tenant, source, event_id)
);
"""


def require_identifier(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-blank string")


def require_integer(value, name, *, minimum=0):
    if type(value) is not int or not minimum <= value <= SQLITE_INT_MAX:
        raise ValueError(f"{name} must be an integer from {minimum} to {SQLITE_INT_MAX}")


class Forbidden(Exception):
    """The verified caller lacks tenant membership."""


class NotFound(Exception):
    """The resource is absent or outside the caller's scope."""


class Conflict(Exception):
    """An idempotency key was reused with different input."""


class QuotaExceeded(Exception):
    status = 429


@dataclass(frozen=True)
class TenantLimits:
    active_tasks: int
    queued_tasks: int
    active_model_calls: int
    requests_per_minute: int
    tokens_per_minute: int

    def __post_init__(self):
        for name, value in vars(self).items():
            require_integer(value, name)


@dataclass(frozen=True)
class TaskLease:
    tenant: str
    task_id: str
    payload: str
    sequence: int


@dataclass(frozen=True)
class ModelResult:
    content: str
    tokens: int
    cost_micros: int


class TenantPlatform:
    def __init__(self, database, *, global_tasks, tasks_per_user, clock):
        require_integer(global_tasks, "global_tasks")
        require_integer(tasks_per_user, "tasks_per_user")
        self.database = database
        self.global_tasks = global_tasks
        self.tasks_per_user = tasks_per_user
        self.clock = clock
        with closing(sqlite3.connect(database, timeout=10)) as db:
            db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA + "\nCOMMIT;")

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.database, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def provision(self, tenant, limits, members):
        """Operator-only onboarding. User IDs come from a verified identity source."""
        require_identifier(tenant, "tenant")
        members = tuple(members)
        for member in members:
            require_identifier(member, "user_id")
        with self.transaction() as db:
            db.execute(
                """INSERT INTO tenant (id, task_limit, queue_limit, chat_limit,
                       requests_per_minute, tokens_per_minute) VALUES (?, ?, ?, ?, ?, ?)""",
                (tenant, limits.active_tasks, limits.queued_tasks, limits.active_model_calls,
                 limits.requests_per_minute, limits.tokens_per_minute),
            )
            db.executemany("INSERT INTO member VALUES (?, ?)", ((tenant, user) for user in members))

    @staticmethod
    def _authorize(db, tenant, user):
        if not db.execute(
            "SELECT 1 FROM member WHERE tenant = ? AND user_id = ?", (tenant, user)
        ).fetchone():
            raise Forbidden("Tenant membership required")

    def submit_task(self, tenant, user, task_id, payload):
        require_identifier(task_id, "task_id")
        with self.transaction() as db:
            self._authorize(db, tenant, user)
            old = db.execute(
                "SELECT owner, payload, state FROM task WHERE tenant = ? AND id = ?",
                (tenant, task_id),
            ).fetchone()
            if old:
                if old["owner"] != user:
                    raise NotFound(task_id)
                if old["payload"] != payload:
                    raise Conflict(task_id)
                return old["state"]
            quota = db.execute(
                """SELECT COUNT(task.seq) AS queued, tenant.queue_limit
                   FROM tenant LEFT JOIN task
                       ON task.tenant = tenant.id AND task.state = 'queued'
                   WHERE tenant.id = ? GROUP BY tenant.id""",
                (tenant,),
            ).fetchone()
            if quota["queued"] >= quota["queue_limit"]:
                raise QuotaExceeded("Tenant backlog is full")
            db.execute(
                "INSERT INTO task (tenant, id, owner, payload) VALUES (?, ?, ?, ?)",
                (tenant, task_id, user, payload),
            )
            return "queued"

    def pick_task(self):
        """Operator-only dispatch. Advance rotation only when a task is admitted."""
        with self.transaction() as db:
            active = db.execute("SELECT COUNT(*) FROM task WHERE state = 'running'").fetchone()[0]
            if active >= self.global_tasks:
                return None
            row = db.execute(
                """SELECT q.* FROM task AS q JOIN tenant ON tenant.id = q.tenant
                   WHERE q.state = 'queued'
                     AND q.seq = (SELECT MIN(seq) FROM task
                                 WHERE tenant = q.tenant AND state = 'queued')
                     AND (SELECT COUNT(*) FROM task
                          WHERE tenant = q.tenant AND state = 'running') < tenant.task_limit
                     AND (SELECT COUNT(*) FROM task
                          WHERE owner = q.owner AND state = 'running') < ?
                   ORDER BY tenant.last_dispatch, q.seq LIMIT 1""",
                (self.tasks_per_user,),
            ).fetchone()
            if row is None:
                return None
            db.execute("UPDATE task SET state = 'running' WHERE seq = ?", (row["seq"],))
            db.execute(
                "UPDATE tenant SET last_dispatch = (SELECT MAX(last_dispatch) + 1 FROM tenant) WHERE id = ?",
                (row["tenant"],),
            )
            return TaskLease(row["tenant"], row["id"], row["payload"], row["seq"])

    def get_task(self, tenant, user, task_id):
        with self.transaction() as db:
            self._authorize(db, tenant, user)
            row = db.execute(
                "SELECT id, payload, state FROM task WHERE tenant = ? AND owner = ? AND id = ?",
                (tenant, user, task_id),
            ).fetchone()
            if row is None:
                raise NotFound(task_id)
            return dict(row)

    def settle_task(self, lease, *, cost_micros, tokens, worker_ms, cancelled=False):
        """Operator-only settlement. Reconcile a failed or cancelled worker through this path."""
        with self.transaction() as db:
            row = db.execute(
                "SELECT state FROM task WHERE tenant = ? AND id = ? AND seq = ?",
                (lease.tenant, lease.task_id, lease.sequence),
            ).fetchone()
            if row is None or row["state"] == "queued":
                raise NotFound(lease.task_id)
            state = "cancelled" if cancelled else "done"
            if row["state"] != "running" and row["state"] != state:
                raise Conflict(lease.task_id)
            inserted = self._record_usage(
                db, lease.tenant, "task", lease.task_id, cost_micros, tokens, worker_ms
            )
            if inserted:
                db.execute("UPDATE task SET state = ? WHERE seq = ?", (state, lease.sequence))
            return inserted

    def put_session(self, tenant, user, session_id, content):
        require_identifier(session_id, "session_id")
        with self.transaction() as db:
            self._authorize(db, tenant, user)
            result = db.execute(
                """INSERT INTO session VALUES (?, ?, ?, ?)
                   ON CONFLICT (tenant, id) DO UPDATE SET content = excluded.content
                   WHERE session.owner = excluded.owner""",
                (tenant, session_id, user, content),
            )
            if result.rowcount == 0:
                raise NotFound(session_id)

    def get_session(self, tenant, user, session_id):
        with self.transaction() as db:
            self._authorize(db, tenant, user)
            row = db.execute(
                "SELECT content FROM session WHERE tenant = ? AND owner = ? AND id = ?",
                (tenant, user, session_id),
            ).fetchone()
            if row is None:
                raise NotFound(session_id)
            return row["content"]

    def reserve_model_attempt(self, tenant, user, request_id, attempt_id, model, reserved_tokens):
        """Return True once per attempt. Only that caller may forward to the provider."""
        require_identifier(request_id, "request_id")
        require_identifier(attempt_id, "attempt_id")
        require_identifier(model, "model")
        require_integer(reserved_tokens, "reserved_tokens", minimum=1)
        with self.transaction() as db:
            now = self.clock()
            self._authorize(db, tenant, user)
            old = db.execute(
                """SELECT owner, request_id, model, reserved_tokens FROM attempt
                   WHERE tenant = ? AND id = ?""",
                (tenant, attempt_id),
            ).fetchone()
            if old:
                if old["owner"] != user:
                    raise NotFound(attempt_id)
                if tuple(old) != (user, request_id, model, reserved_tokens):
                    raise Conflict(attempt_id)
                return False
            limit = db.execute("SELECT * FROM tenant WHERE id = ?", (tenant,)).fetchone()
            active = db.execute(
                "SELECT COUNT(*) FROM attempt WHERE tenant = ? AND actual_tokens IS NULL",
                (tenant,),
            ).fetchone()[0]
            window = db.execute(
                """SELECT COALESCE(actual_tokens, reserved_tokens) AS tokens
                   FROM attempt WHERE tenant = ? AND (started_at > ? OR actual_tokens IS NULL)""",
                (tenant, now - 60),
            ).fetchall()
            if (active >= limit["chat_limit"]
                    or len(window) >= limit["requests_per_minute"]
                    or sum(row["tokens"] for row in window) + reserved_tokens > limit["tokens_per_minute"]):
                raise QuotaExceeded("Tenant model quota exceeded")
            db.execute(
                "INSERT INTO attempt VALUES (?, ?, ?, ?, ?, ?, ?, NULL)",
                (tenant, attempt_id, user, request_id, model, now, reserved_tokens),
            )
            return True

    def settle_model_attempt(self, tenant, attempt_id, *, actual_tokens, cost_micros):
        """Operator-only settlement with actual usage, including billable provider failures."""
        with self.transaction() as db:
            row = db.execute(
                "SELECT 1 FROM attempt WHERE tenant = ? AND id = ?", (tenant, attempt_id)
            ).fetchone()
            if row is None:
                raise NotFound(attempt_id)
            inserted = self._record_usage(
                db, tenant, "model", attempt_id, cost_micros, actual_tokens, 0
            )
            if inserted:
                db.execute(
                    "UPDATE attempt SET actual_tokens = ? WHERE tenant = ? AND id = ?",
                    (actual_tokens, tenant, attempt_id),
                )
            return inserted

    def invoke_model(self, tenant, user, request_id, attempt_id, model, reserved_tokens, call_provider):
        """Run a quota-checked attempt with an injected model provider."""
        if not self.reserve_model_attempt(tenant, user, request_id, attempt_id, model, reserved_tokens):
            raise Conflict(attempt_id)

        # If the provider fails ambiguously, keep the reservation pending for reconciliation.
        result = call_provider(model, reserved_tokens)
        self.settle_model_attempt(
            tenant, attempt_id, actual_tokens=result.tokens, cost_micros=result.cost_micros
        )
        return result.content

    @staticmethod
    def _record_usage(db, tenant, source, event_id, cost_micros, tokens, worker_ms):
        require_integer(cost_micros, "cost_micros")
        require_integer(tokens, "tokens")
        require_integer(worker_ms, "worker_ms")
        event = (tenant, source, event_id)
        amounts = (cost_micros, tokens, worker_ms)
        result = db.execute(
            """INSERT INTO usage VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT (tenant, source, event_id) DO NOTHING""",
            event + amounts,
        )
        if result.rowcount:
            return True
        old = db.execute(
            """SELECT cost_micros, tokens, worker_ms FROM usage
               WHERE tenant = ? AND source = ? AND event_id = ?""",
            event,
        ).fetchone()
        if tuple(old) != amounts:
            raise Conflict(event_id)
        return False

    def spend(self, tenant, user):
        with self.transaction() as db:
            self._authorize(db, tenant, user)
            rows = db.execute(
                "SELECT cost_micros, tokens, worker_ms FROM usage WHERE tenant = ?",
                (tenant,),
            )
            totals = {"events": 0, "cost_micros": 0, "tokens": 0, "worker_ms": 0}
            for row in rows:
                totals["events"] += 1
                for column in row.keys():
                    totals[column] += row[column]
            return totals
