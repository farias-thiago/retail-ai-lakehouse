"""Minimal Microsoft Fabric REST client for the personal tenant.

Tokens come from the Azure CLI with its own config directory (~/.azure-personal), so this project can never pick up
another tenant's login. Long-running operations (HTTP 202) are polled until they finish.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.error
import urllib.request

from retail_lakehouse.settings import require

API = "https://api.fabric.microsoft.com/v1"
AZURE_CONFIG_DIR = os.path.expanduser("~/.azure-personal")


class FabricError(RuntimeError):
    pass


def token(resource: str = "https://api.fabric.microsoft.com") -> str:
    env = {**os.environ, "AZURE_CONFIG_DIR": AZURE_CONFIG_DIR}
    out = subprocess.run(
        [
            "az",
            "account",
            "get-access-token",
            "--resource",
            resource,
            "--tenant",
            require("FABRIC_TENANT"),
            "-o",
            "json",
        ],
        capture_output=True,
        text=True,
        check=True,
        env=env,
    )
    return json.loads(out.stdout)["accessToken"]


def call(method: str, path: str, body: dict | None = None, *, wait: bool = True) -> dict:
    url = path if path.startswith("http") else API + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bearer {token()}")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req) as resp:
            status, headers, raw = resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as e:
        raise FabricError(f"{method} {path} -> {e.code}: {e.read().decode()[:800]}") from None
    if status == 202 and wait and headers.get("Location"):
        return _wait(headers["Location"], int(headers.get("Retry-After", "5")))
    return json.loads(raw) if raw else {}


def _wait(location: str, retry: int) -> dict:
    while True:
        time.sleep(retry)
        op = call("GET", location, wait=False)
        state = op.get("status")
        if state == "Succeeded":
            try:
                return call("GET", location.rstrip("/") + "/result", wait=False)
            except FabricError:
                return op
        if state in ("Failed", "Undefined"):
            raise FabricError(f"operation failed: {json.dumps(op)[:800]}")


def find(items: list[dict], name: str) -> dict | None:
    return next((i for i in items if i.get("displayName") == name), None)
