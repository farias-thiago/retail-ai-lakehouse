"""Query a Fabric SQL analytics endpoint with an Entra token from the personal Azure CLI login."""

from __future__ import annotations

import struct

import pyodbc

from retail_lakehouse.fabric_api import token

SQL_COPT_SS_ACCESS_TOKEN = 1256


def connect(server: str, database: str) -> pyodbc.Connection:
    raw = token("https://database.windows.net/").encode("utf-16-le")
    attrs = {SQL_COPT_SS_ACCESS_TOKEN: struct.pack(f"<I{len(raw)}s", len(raw), raw)}
    return pyodbc.connect(
        f"Driver={{ODBC Driver 18 for SQL Server}};Server={server},1433;Database={database};Encrypt=yes;",
        attrs_before=attrs,
    )
