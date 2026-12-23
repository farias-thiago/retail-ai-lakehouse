"""Snowflake connection for this project.

Reads a dedicated config (default ``~/.snowflake-personal/connections.toml``) and refuses to run against any
account other than the project account, so a script can never touch another Snowflake account by mistake.
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

import snowflake.connector

from retail_lakehouse.settings import require

CONFIG_PATH = Path(os.environ.get("RETAIL_SF_CONFIG", "~/.snowflake-personal/connections.toml")).expanduser()
CONNECTION_NAME = os.environ.get("RETAIL_SF_CONNECTION", "personal")


def expected_account() -> str:
    return require("RETAIL_SF_ACCOUNT").upper()


class WrongAccountError(RuntimeError):
    """Raised when the connection points at an account other than the project account."""


def load_connection_params(path: Path = CONFIG_PATH, name: str = CONNECTION_NAME) -> dict:
    with path.open("rb") as f:
        cfg = tomllib.load(f)
    params = dict(cfg[name])
    expected = expected_account()
    if params.get("account", "").upper() != expected:
        raise WrongAccountError(f"connection '{name}' points at {params.get('account')!r}, expected {expected}")
    if "private_key_file" in params:
        params["private_key_file"] = str(Path(params["private_key_file"]).expanduser())
    return params


def connect(**overrides) -> snowflake.connector.SnowflakeConnection:
    params = load_connection_params() | overrides
    conn = snowflake.connector.connect(**params)
    org, acct = conn.cursor().execute("select current_organization_name(), current_account_name()").fetchone()
    if f"{org}-{acct}".upper() != expected_account():
        conn.close()
        raise WrongAccountError(f"connected to {org}-{acct}, expected {expected_account()}")
    return conn
