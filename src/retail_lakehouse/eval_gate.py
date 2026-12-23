"""CI gate for the two LLM steps, without a Snowflake connection.

The eval scripts write evals/*_metrics.json from a live run; this gate checks what is committed:
  1. the metrics were produced with the prompt version the dbt project uses now (a prompt change needs a new eval);
  2. on the test period, no metric is worse than the committed baseline.

    python -m retail_lakehouse.eval_gate
"""

from __future__ import annotations

import json
import sys

from retail_lakehouse import evaluate_er, evaluate_reviews
from retail_lakehouse.prompts import ROOT, current_version

CHECKS = {
    "er": (evaluate_er.METRICS, evaluate_er.BASELINE, evaluate_er.gate),
    "reviews": (evaluate_reviews.METRICS, evaluate_reviews.BASELINE, evaluate_reviews.gate),
}


def run() -> list[str]:
    problems = []
    for use_case, (metrics_path, baseline_path, gate) in CHECKS.items():
        metrics = json.loads((ROOT / metrics_path).read_text())
        baseline = json.loads((ROOT / baseline_path).read_text())
        version = current_version(use_case)
        if metrics.get("prompt_version") != version:
            problems.append(
                f"{use_case}: metrics are for prompt {metrics.get('prompt_version')}, the project uses {version}; "
                "run the eval and commit evals/"
            )
        problems += [f"{use_case}: {w}" for w in gate(metrics, baseline)]
    return problems


def main() -> None:
    problems = run()
    for p in problems:
        print("FAIL", p)
    print("eval gate: " + ("PASS" if not problems else f"{len(problems)} problem(s)"))
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
