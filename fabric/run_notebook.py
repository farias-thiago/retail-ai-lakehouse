"""Run nb_demand_forecast on demand and wait for it (the pipeline runs it on schedule).

python fabric/run_notebook.py
"""

from __future__ import annotations

import json
import time
import urllib.request
from pathlib import Path

from retail_lakehouse.fabric_api import API, call, find, token

ws = json.loads((Path(__file__).with_name("environment.json")).read_text())["workspace_id"]


def run(name: str = "nb_demand_forecast") -> dict:
    nb = find(call("GET", f"/workspaces/{ws}/notebooks")["value"], name)
    req = urllib.request.Request(
        f"{API}/workspaces/{ws}/items/{nb['id']}/jobs/instances?jobType=RunNotebook", data=b"{}", method="POST"
    )
    req.add_header("Authorization", f"Bearer {token()}")
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req) as resp:
        location = resp.headers["Location"]
    started = time.time()
    while True:
        time.sleep(20)
        job = call("GET", location, wait=False)
        print(f"{time.time() - started:5.0f}s {job['status']}", flush=True)
        if job["status"] in ("Completed", "Failed", "Cancelled", "Deduped"):
            return job


if __name__ == "__main__":
    job = run()
    if job["status"] != "Completed":
        raise SystemExit(json.dumps(job.get("failureReason"), indent=2))
