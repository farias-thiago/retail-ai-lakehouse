#!/usr/bin/env bash
# Runs dbt against the project's own Snowflake account, with credentials read from the personal config.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
eval "$("$ROOT/.venv/bin/python" -W ignore - <<'PY'
from retail_lakehouse.sf import load_connection_params
p = load_connection_params()
print(f'export RETAIL_SF_ACCOUNT="{p["account"]}" RETAIL_SF_USER="{p["user"]}" RETAIL_SF_PRIVATE_KEY="{p["private_key_file"]}"')
PY
)"
cd "$ROOT/dbt"
exec "$ROOT/.venv/bin/dbt" "$@" --profiles-dir "$ROOT/dbt"
