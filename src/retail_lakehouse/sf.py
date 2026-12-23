"""Snowflake connection for this project.

Reads a dedicated config (default ``~/.snowflake-personal/connections.toml``) and refuses to run against any
account other than the project account, so a script can never touch another Snowflake account by mistake.
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

import snowflake.connector

CONFIG_PATH = Path(os.environ.get("RETAIL_SF_CONFIG", "~/.snowflake-personal/connections.toml")).expanduser()
CONNECTION_NAME = os.environ.get("RETAIL_SF_CONNECTION", "personal")
EXPECTED_ACCOUNT = os.environ.get("RETAIL_SF_ACCOUNT", "FIKUNFX-EV81942")


class WrongAccountError(RuntimeError):
    """Raised when the connection points at an account other than the project account."""


def load_connection_params(path: Path = CONFIG_PATH, name: str = CONNECTION_NAME) -> dict:
    with path.open("rb") as f:
        cfg = tomllib.load(f)
    params = dict(cfg[name])
    if params.get("account", "").upper() != EXPECTED_ACCOUNT:
        raise WrongAccountError(f"connection '{name}' points at {params.get('account')!r}, expected {EXPECTED_ACCOUNT}")
    if "private_key_file" in params:
        params["private_key_file"] = str(Path(params["private_key_file"]).expanduser())
    return params


def connect(**overrides) -> snowflake.connector.SnowflakeConnection:
    params = load_connection_params() | overrides
    conn = snowflake.connector.connect(**params)
    org, acct = conn.cursor().execute("select current_organization_name(), current_account_name()").fetchone()
    if f"{org}-{acct}".upper() != EXPECTED_ACCOUNT:
        conn.close()
        raise WrongAccountError(f"connected to {org}-{acct}, expected {EXPECTED_ACCOUNT}")
    return conn
