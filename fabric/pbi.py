"""Power BI REST helpers for the semantic model: refresh (Direct Lake framing) and DAX queries."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from pathlib import Path

from retail_lakehouse.fabric_api import call, find, token

PBI = "https://api.powerbi.com/v1.0/myorg"
WS = json.loads((Path(__file__).with_name("environment.json")).read_text())["workspace_id"]


def _req(method: str, path: str, body: dict | None = None):
    req = urllib.request.Request(PBI + path, data=json.dumps(body).encode() if body else None, method=method)
    req.add_header("Authorization", f"Bearer {token('https://analysis.windows.net/powerbi/api')}")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{method} {path} -> {e.code}: {e.read().decode()[:1500]}") from None


def model_id(name: str = "Retail Lakehouse") -> str:
    return find(call("GET", f"/workspaces/{WS}/semanticModels")["value"], name)["id"]


def refresh(name: str = "Retail Lakehouse") -> dict:
    mid = model_id(name)
    _req("POST", f"/groups/{WS}/datasets/{mid}/refreshes", {"type": "full"})
    while True:
        time.sleep(10)
        last = _req("GET", f"/groups/{WS}/datasets/{mid}/refreshes?$top=1")["value"][0]
        if last["status"] != "Unknown":
            return last


def dax(query: str, name: str = "Retail Lakehouse") -> list[dict]:
    out = _req(
        "POST",
        f"/groups/{WS}/datasets/{model_id(name)}/executeQueries",
        {"queries": [{"query": query}], "serializerSettings": {"includeNulls": True}},
    )
    return out["results"][0]["tables"][0]["rows"]
