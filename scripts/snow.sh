#!/usr/bin/env bash
# Runs the Snowflake CLI against the project's own config only (never ~/.snowflake).
set -euo pipefail
export SNOWFLAKE_HOME="${SNOWFLAKE_HOME_PERSONAL:-$HOME/.snowflake-personal}"
CONFIG="$SNOWFLAKE_HOME/connections.toml"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# The environment wins over .env, as in retail_lakehouse.settings.
if [ -z "${RETAIL_SF_ACCOUNT:-}" ] && [ -f "$ROOT/.env" ]; then set -a; . "$ROOT/.env"; set +a; fi
: "${RETAIL_SF_ACCOUNT:?set RETAIL_SF_ACCOUNT in .env (see .env.example)}"
grep -qi "account = \"$RETAIL_SF_ACCOUNT\"" "$CONFIG" || { echo "refusing: $CONFIG is not the project account" >&2; exit 1; }
exec "${SNOW_BIN:-$HOME/.local/bin/snow}" --config-file "$CONFIG" "$@"
