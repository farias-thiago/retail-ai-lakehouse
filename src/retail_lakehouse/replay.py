"""Replay the daily batches: load a day into RAW, then build and test the dbt project on it.

    python -m retail_lakehouse.replay 2024-01-02 2024-01-14          # one run per day
    python -m retail_lakehouse.replay 2024-01-15 2024-04-20 --step 7  # one run per week

A late event loaded on day N for a change that happened on day N-2 is picked up by the run of day N, which rebuilds
the history of that key; the SCD2 checks compare the final history with the ground truth.
"""

from __future__ import annotations

import argparse
import subprocess
import time
from datetime import date, timedelta
from pathlib import Path

from retail_lakehouse import load

ROOT = Path(__file__).resolve().parents[2]


def dbt(*args: str) -> None:
    subprocess.run([str(ROOT / "scripts" / "dbt.sh"), *args], check=True, cwd=ROOT)


def run(first: date, last: date, step: int = 1) -> None:
    day = first
    while day <= last:
        through = min(day + timedelta(days=step - 1), last)
        started = time.time()
        load.main(["replay", day.isoformat(), through.isoformat()])
        dbt("build", "--exclude", "test_type:unit")
        print(f"== {day} .. {through} done in {time.time() - started:.0f}s", flush=True)
        day = through + timedelta(days=1)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("first", type=date.fromisoformat)
    p.add_argument("last", type=date.fromisoformat)
    p.add_argument("--step", type=int, default=1)
    a = p.parse_args()
    run(a.first, a.last, a.step)
