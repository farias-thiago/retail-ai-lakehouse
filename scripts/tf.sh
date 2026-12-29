#!/usr/bin/env bash
# Runs Terraform on terraform/snowflake against the project's own Snowflake account, with the credentials read from
# the personal config (never typed, never in Git), like scripts/dbt.sh.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
eval "$("$ROOT/.venv/bin/python" -W ignore - <<'PY'
from retail_lakehouse.sf import load_connection_params
p = load_connection_params()
org, account = p["account"].split("-", 1)
print(f'export TF_VAR_organization="{org}" TF_VAR_account="{account}" TF_VAR_user="{p["user"]}" '
      f'TF_VAR_private_key_path="{p["private_key_file"]}"')
PY
)"
cd "$ROOT/terraform/snowflake"
exec terraform "$@"
