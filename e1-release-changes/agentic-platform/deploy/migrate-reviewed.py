"""Run a reviewed expand migration on the configured database in one transaction."""

import sys
from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text
from src.agentic_platform.core.db.postgres import write_postgres_db


def column_contract(connection):
    rows = connection.execute(
        text("""
        SELECT c.relname, a.attname, format_type(a.atttypid, a.atttypmod),
               a.attnotnull, a.atthasdef OR a.attidentity <> '' OR a.attgenerated <> ''
        FROM pg_attribute a
        JOIN pg_class c ON c.oid = a.attrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
          AND a.attnum > 0 AND NOT a.attisdropped
    """)
    )
    return {
        (table, name): (kind, required, default)
        for table, name, kind, required, default in rows
    }


def verify_expansion(before, after):
    for key, (kind, required, default) in before.items():
        if key not in after:
            sys.exit(f"Expand-only release removed {key}")
        new_kind, new_required, new_default = after[key]
        if (
            kind != new_kind
            or (new_required and not required)
            or (default and not new_default)
        ):
            sys.exit(f"Expand-only release changed the write contract for {key}")
    existing_tables = {table for table, name in before}
    for key in after.keys() - before.keys():
        _, required, default = after[key]
        if key[0] in existing_tables and required and not default:
            sys.exit(f"New required column without a default: {key}")


baseline, approved_head = sys.argv[1:]
config = Config("alembic.ini")
scripts = ScriptDirectory.from_config(config)
if scripts.get_heads() != [approved_head]:
    sys.exit("Candidate must have the single approved migration head")
# Reject unrelated or reversed history before opening the deployment transaction.
list(scripts.iterate_revisions(approved_head, baseline))
with write_postgres_db.begin() as connection:
    connection.execute(text("SET LOCAL lock_timeout = '5s'"))
    connection.execute(text("SET LOCAL statement_timeout = '60s'"))
    if not connection.scalar(
        text("SELECT pg_try_advisory_xact_lock(hashtext('agentic-platform-alembic'))")
    ):
        sys.exit("Another schema release is in progress")
    current = MigrationContext.configure(connection)
    if current.get_current_heads() != (baseline,):
        sys.exit("Live revision differs from approved baseline")
    before = column_contract(connection)
    config.attributes["connection"] = connection
    command.upgrade(config, approved_head)
    verify_expansion(before, column_contract(connection))
    if current.get_current_heads() != (approved_head,):
        sys.exit("Migration failed to reach the approved head")
