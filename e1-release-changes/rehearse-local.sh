#!/usr/bin/env bash
# Requires PostgreSQL with pgvector and uuid-ossp, uv, and a tracked baseline checkout.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
candidate="$root/repos/agentic-platform"
sandbox=$(mktemp -d)
started=false
stop_database() {
    if [[ "$started" == true ]]; then pg_ctl -D "$sandbox/data" -m fast stop; fi
}
trap stop_database EXIT
export PGPORT
PGPORT=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
export PG_USER=postgres PG_READ_ONLY_USER=postgres PG_DATABASE=rehearsal ENVIRONMENT=local
export PG_PASSWORD PG_READ_ONLY_PASSWORD PG_CONNECTION_URL="localhost:$PGPORT"
PG_PASSWORD=$(python3 -c 'import secrets; print(secrets.token_hex(24))')
PG_READ_ONLY_PASSWORD=$PG_PASSWORD
export AWS_SHARED_CREDENTIALS_FILE=/dev/null AWS_CONFIG_FILE=/dev/null
export AWS_DEFAULT_REGION=us-east-1 AWS_EC2_METADATA_DISABLED=true
export PGOPTIONS='-c lock_timeout=5s -c statement_timeout=60s'
export DEPLOYED_REVISION=ceb61c324258
initdb -D "$sandbox/data" -U postgres -A scram-sha-256 --pwfile=<(echo "$PG_PASSWORD") >/dev/null
pg_ctl -D "$sandbox/data" -l "$sandbox/postgres.log" -o "-h 127.0.0.1 -k $sandbox -p $PGPORT" start
started=true
export PGPASSWORD="$PG_PASSWORD"
createdb -h localhost -U postgres rehearsal
git clone --quiet --no-hardlinks "$candidate" "$sandbox/previous"
git -C "$sandbox/previous" checkout -q d94cc2f
(cd "$sandbox/previous" && uv sync --locked --quiet)
"$candidate/deploy/rehearse-migration.sh" "$sandbox/previous" "$candidate"
# Inject migration variants exclusively in a disposable checkout.
git clone --quiet --no-hardlinks "$candidate" "$sandbox/variant"
cp "$candidate"/deploy/{check-db-report.py,rehearse-migration.sh,migrate-reviewed.py} "$sandbox/variant/deploy/"
cp "$candidate/alembic/env.py" "$sandbox/variant/alembic/env.py"
migration="$sandbox/variant/alembic/versions/ee1234567abc_release_fixture.py"
cat > "$migration" <<'MIGRATION'
from alembic import op
revision = "ee1234567abc"
down_revision = "ceb61c324258"

def upgrade():
    op.execute("ALTER TABLE platform_user ADD COLUMN release_note TEXT")
MIGRATION
# Use fresh databases on this private, ephemeral server for independent rehearsals.
reset_rehearsal() {
    dropdb -h localhost -U postgres rehearsal
    createdb -h localhost -U postgres rehearsal
}
reset_rehearsal
"$candidate/deploy/rehearse-migration.sh" "$sandbox/previous" "$sandbox/variant"
echo "PASS: nullable column migration preserved data and both app versions"
cat >> "$migration" <<'MIGRATION'
    op.execute("DELETE FROM platform_user")
MIGRATION
reset_rehearsal
if "$candidate/deploy/rehearse-migration.sh" "$sandbox/previous" "$sandbox/variant"; then
    echo "Data-loss fixture unexpectedly passed" >&2
    exit 1
fi
result=$(psql -XAt -h localhost -U postgres -d rehearsal -c "SELECT version_num FROM alembic_version")
test "$result" = ee1234567abc
test "$(psql -XAt -h localhost -U postgres -d rehearsal -c 'SELECT count(*) FROM platform_user')" = 0
echo "PASS: migration completed but loss of the seeded row blocked promotion"

# Use the actual deployment transaction for stale approval, lock contention and success.
reset_rehearsal
(cd "$sandbox/previous" && uv run --frozen alembic upgrade "$DEPLOYED_REVISION")
# Restore the additive fixture body for the deployment tests.
sed -i.bak '/DELETE FROM platform_user/d' "$migration"
cd "$sandbox/variant"
export PYTHONPATH="$PWD"
uv run --frozen python - <<'PYTEST'
import os
import subprocess
import sys
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

engine = create_engine(URL.create("postgresql", username="postgres", password=os.environ["PG_PASSWORD"],
                                  host="localhost", port=int(os.environ["PGPORT"]), database="rehearsal"))
def check(baseline, head, error=None):
    result = subprocess.run([sys.executable, "deploy/migrate-reviewed.py", baseline, head],
                            capture_output=True, text=True)
    if error is None:
        assert result.returncode == 0, result.stderr
    else:
        assert result.returncode != 0 and error in result.stderr, result.stderr

base = os.environ["DEPLOYED_REVISION"]
check("cf7b9ef1aebd", "ee1234567abc", "Live revision differs")
check(base, base, "single approved migration head")
with engine.begin() as conn:
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('agentic-platform-alembic'))"))
    check(base, "ee1234567abc", "Another schema release")
check(base, "ee1234567abc")
with engine.connect() as conn:
    assert conn.scalar(text("select version_num from alembic_version")) == "ee1234567abc"
    assert conn.scalar(text("select count(*) from information_schema.columns where table_name='platform_user' and column_name='release_note'")) == 1
from pathlib import Path
removed = Path("alembic/versions/ee1234567abd_contract_fixture.py")
removed.write_text("""from alembic import op
revision = "ee1234567abd"
down_revision = "ee1234567abc"
def upgrade():
    op.execute("ALTER TABLE platform_user DROP COLUMN release_note")
""")
check("ee1234567abc", "ee1234567abd", "Expand-only release removed")
with engine.connect() as conn:
    assert conn.scalar(text("select version_num from alembic_version")) == "ee1234567abc"
    assert conn.scalar(text("select count(*) from information_schema.columns where table_name='platform_user' and column_name='release_note'")) == 1
print("PASS: stale baseline, changed head and concurrent migration blocked; additive migration committed; removed column rolled back.")
PYTEST
