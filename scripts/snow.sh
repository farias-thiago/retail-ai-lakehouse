#!/usr/bin/env bash
# Runs the Snowflake CLI against the project's own config only (never ~/.snowflake).
set -euo pipefail
export SNOWFLAKE_HOME="${SNOWFLAKE_HOME_PERSONAL:-$HOME/.snowflake-personal}"
CONFIG="$SNOWFLAKE_HOME/connections.toml"
grep -q 'account = "FIKUNFX-EV81942"' "$CONFIG" || { echo "refusing: $CONFIG is not the project account" >&2; exit 1; }
exec "${SNOW_BIN:-$HOME/.local/bin/snow}" --config-file "$CONFIG" "$@"
