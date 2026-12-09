#!/usr/bin/env bash
# Run ONLY against a fresh disposable database. The old and new checkouts have independent venvs.
set -euo pipefail
previous=$(cd "${1:?previous checkout}" && pwd)
candidate=$(cd "${2:?candidate checkout}" && pwd)
: "${DEPLOYED_REVISION:?}" "${PG_DATABASE:?}" "${PG_USER:?}" "${PG_PASSWORD:?}"
test "$PG_DATABASE" = rehearsal
test "${ENVIRONMENT:-}" = local
test "$PG_CONNECTION_URL" = "localhost:${PGPORT:-5432}"
export PGPASSWORD="$PG_PASSWORD"
db=(psql -X -v ON_ERROR_STOP=1 -h localhost -U "$PG_USER" -d rehearsal)
test "$("${db[@]}" -Atc "SELECT count(*) FROM pg_tables WHERE schemaname='public'")" = 0
(cd "$previous" && uv run --frozen alembic upgrade "$DEPLOYED_REVISION")
"${db[@]}" -c "INSERT INTO platform_user (user_id, organization_id) VALUES ('release-probe', 'synthetic')"
test "$("${db[@]}" -Atc 'SELECT version_num FROM alembic_version')" = "$DEPLOYED_REVISION"
(
    cd "$candidate"
    head=$(uv run --frozen python -c 'from alembic.config import Config; from alembic.script import ScriptDirectory; head, = ScriptDirectory.from_config(Config("alembic.ini")).get_heads(); print(head)')
    PYTHONPATH="$PWD" uv run --frozen python deploy/migrate-reviewed.py "$DEPLOYED_REVISION" "$head"
)
test "$("${db[@]}" -Atc "SELECT organization_id FROM platform_user WHERE user_id='release-probe'")" = synthetic
reports=$(mktemp -d)
trap 'rm -f "$reports"/probe.xml; rmdir "$reports"' EXIT
for tree in "$previous" "$candidate"; do
    (cd "$tree" && uv run --frozen pytest --confcutdir=tests/integ \
        tests/integ/gateways/memory_gateway/test_memory_gateway_pg_scoping.py --junitxml="$reports/probe.xml")
    python3 "$candidate/deploy/check-db-report.py" "$reports/probe.xml"
done
