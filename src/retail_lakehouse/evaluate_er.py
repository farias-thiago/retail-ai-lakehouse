"""Score loyalty sign-up entity resolution against the ground truth, and compare it with simpler methods.

Every method decides from the same candidate pairs (AI.AI_ER_CANDIDATES), so the comparison isolates the decision:

    exact_keys       rules only: link when given name + surname + birthday, or surname + birthday + postcode, match
    embedding_only   link to the nearest candidate by embedding similarity above a threshold tuned on January
    fuzzy_score      link when the comparison score reaches the auto-match threshold (no LLM)
    pipeline         fuzzy_score plus the LLM judge on the ambiguous band (what the pipeline does)

The pipeline's decisions are re-derived here from the candidates and the judge's answers, independently of the SQL
model, and must equal AI.AI_SIGNUP_RESOLUTION. Thresholds are chosen on January sign-ups (dev); the metrics that
count are February to April (test).

Truth note: a sign-up from a customer whose data was erased before the sign-up cannot be linked (the personal data
is gone), so the expected outcome there is a new customer.

    python -m retail_lakehouse.evaluate_er
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import yaml

from retail_lakehouse.prompts import current_version
from retail_lakehouse.sf import connect

TRUTH = Path("data/truth/loyalty_signups.parquet")
METRICS = Path("evals/er_metrics.json")
BASELINE = Path("evals/er_baseline.json")
# Gate: on the test period, the pipeline may not do worse than the baseline on any of these.
HIGHER_IS_BETTER = ["accuracy", "link_precision", "link_recall", "new_customer_accuracy", "repeat_pair_recall"]
DEV_END = pd.Timestamp("2024-02-01")
NEW_KEY_BASE = 100_000_000


@dataclass
class Data:
    signups: pd.DataFrame  # signup_id, signup_ts, expected_key (customer key or None), person
    candidates: pd.DataFrame
    resolution: pd.DataFrame
    auto_match_score: float


def _lower(df: pd.DataFrame) -> pd.DataFrame:
    df.columns = [c.lower() for c in df.columns]
    return df


def load() -> Data:
    truth = pd.read_parquet(TRUTH)
    with connect(role="RETAIL_TRANSFORMER", warehouse="RETAIL_WH", database="RETAIL") as conn:
        cur = conn.cursor()
        signups = _lower(
            cur.execute("select signup_id, signup_ts, _loaded_at from STAGING.STG_LOYALTY_SIGNUPS").fetch_pandas_all()
        )
        erasures = _lower(
            cur.execute(
                "select customer_key, event_ts, _loaded_at from STAGING.STG_CUSTOMER_CHANGES where op = 'D'"
            ).fetch_pandas_all()
        )
        candidates = _lower(
            cur.execute(
                "select c.signup_id, c.signup_ts, c.target_id, c.target_customer_key, c.match_score, c.auto_match, "
                "c.needs_judgement, c.exact_key_match, c.embedding_sim, j.same_person "
                "from AI.AI_ER_CANDIDATES c left join AI.AI_ER_JUDGEMENTS j using (judgement_key)"
            ).fetch_pandas_all()
        )
        resolution = _lower(
            cur.execute(
                "select signup_id, decision, golden_customer_key from AI.AI_SIGNUP_RESOLUTION"
            ).fetch_pandas_all()
        )
    # SQL booleans come back null when an input is missing (no birthday, no postcode): that is "no".
    for col in ["auto_match", "needs_judgement", "exact_key_match"]:
        candidates[col] = candidates[col].fillna(False).astype(bool)
    s = signups.merge(truth, on="signup_id")
    erased = s.merge(erasures, left_on="true_customer_key", right_on="customer_key", how="left", suffixes=("", "_d"))
    erased = erased[(erased.event_ts <= erased.signup_ts) & (erased._loaded_at_d <= erased._loaded_at)].signup_id
    s["erased_before"] = s.signup_id.isin(set(erased))
    s["expected_key"] = s.true_customer_key.where(~s.erased_before)
    s["person"] = s.true_person_id.where(~s.erased_before, "E" + s.true_person_id)
    vars_ = yaml.safe_load(Path("dbt/dbt_project.yml").read_text())["vars"]
    return Data(s.sort_values(["signup_ts", "signup_id"]), candidates, resolution, float(vars_["er_auto_match_score"]))


def resolve(signups: pd.DataFrame, candidates: pd.DataFrame, accept: Callable[[pd.DataFrame], pd.Series]) -> dict:
    """Same rule as the SQL model: best accepted candidate by score; an earlier sign-up passes on its customer."""
    acc = candidates[accept(candidates)].sort_values(["signup_id", "match_score", "target_id"], ascending=[1, 0, 1])
    best = acc.drop_duplicates("signup_id").set_index("signup_id")
    golden: dict[str, int] = {}
    for sid in signups.signup_id:  # signup_ts order, so an earlier sign-up is resolved before it is used
        if sid not in best.index:
            golden[sid] = NEW_KEY_BASE + int(sid[1:])
            continue
        row = best.loc[sid]
        golden[sid] = int(row.target_customer_key) if row.target_id.startswith("C") else golden[row.target_id]
    return golden


def score(signups: pd.DataFrame, golden: dict) -> dict:
    s = signups.assign(golden=signups.signup_id.map(golden))
    linkable = s.expected_key.notna()
    linked = s.golden < NEW_KEY_BASE
    correct_link = linked & (s.golden == s.expected_key)
    # A not-linkable sign-up is right when it starts or joins the golden customer of its own person, and only its own.
    first = s[~linkable].drop_duplicates("person").set_index("person").signup_id.map(golden)
    persons_per_golden = s.groupby("golden").person.nunique()
    ok_new = ~linkable & (s.golden == s.person.map(first)) & (s.golden.map(persons_per_golden) == 1)
    correct = correct_link | ok_new
    # Pairwise clustering over sign-ups: same golden customer vs same real person.
    pairs = s.merge(s, on="golden", suffixes=("", "_b"))
    pred_pairs = pairs[pairs.signup_id < pairs.signup_id_b]
    true_pairs = s.merge(s, on="person", suffixes=("", "_b"))
    true_pairs = true_pairs[true_pairs.signup_id < true_pairs.signup_id_b]
    tp = len(pred_pairs.merge(true_pairs[["signup_id", "signup_id_b"]], on=["signup_id", "signup_id_b"]))
    out = {
        "signups": int(len(s)),
        "accuracy": round(correct.mean(), 4),
        "link_precision": round(correct_link.sum() / max(linked.sum(), 1), 4),
        "link_recall": round(correct_link.sum() / max(linkable.sum(), 1), 4),
        "wrong_links": int((linked & ~correct_link).sum()),
        "new_customer_accuracy": round(ok_new.sum() / max((~linkable).sum(), 1), 4),
        "repeat_pair_recall": round(tp / max(len(true_pairs), 1), 4),
        "repeat_pair_precision": round(tp / max(len(pred_pairs), 1), 4),
        "accuracy_by_case": {k: round(v, 4) for k, v in correct.groupby(s.case).mean().items()},
    }
    out["link_f1"] = round(
        2 * out["link_precision"] * out["link_recall"] / max(out["link_precision"] + out["link_recall"], 1e-9), 4
    )
    return out


def tune_embedding_threshold(d: Data, dev: pd.DataFrame) -> float:
    best_t, best_acc = 0.0, -1.0
    for t in [x / 100 for x in range(80, 100)]:
        acc = score(dev, resolve(dev, d.candidates, lambda c, t=t: c.embedding_sim >= t))["accuracy"]
        if acc > best_acc:
            best_t, best_acc = t, acc
    return best_t


def judge_quality(d: Data) -> dict:
    """The judge alone, on the pairs it saw: is the pair the same person?"""
    s = d.signups.set_index("signup_id")
    band = d.candidates[d.candidates.needs_judgement].copy()

    def is_true(r) -> bool:
        if r.target_id.startswith("C"):
            return s.loc[r.signup_id, "expected_key"] == r.target_customer_key
        return s.loc[r.signup_id, "person"] == s.loc[r.target_id, "person"]

    band["truth"] = band.apply(is_true, axis=1)
    tp = int((band.same_person & band.truth).sum())
    return {
        "pairs": int(len(band)),
        "true_pairs": int(band.truth.sum()),
        "said_same": int(band.same_person.sum()),
        "precision": round(tp / max(int(band.same_person.sum()), 1), 4),
        "recall": round(tp / max(int(band.truth.sum()), 1), 4),
    }


def gate(report: dict, baseline: dict) -> list[str]:
    """What got worse than the baseline on the test period (empty list = pass)."""
    now, base = report["methods"]["pipeline"]["test"], baseline["methods"]["pipeline"]["test"]
    worse = [f"{m}: {now[m]} < {base[m]}" for m in HIGHER_IS_BETTER if now[m] < base[m]]
    if now["wrong_links"] > base["wrong_links"]:
        worse.append(f"wrong_links: {now['wrong_links']} > {base['wrong_links']}")
    return worse


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--check", action="store_true", help="fail if the pipeline is worse than evals/er_baseline.json")
    p.add_argument("--save-baseline", action="store_true")
    args = p.parse_args(argv)
    d = load()
    periods = {"dev": d.signups[d.signups.signup_ts < DEV_END], "test": d.signups[d.signups.signup_ts >= DEV_END]}
    t_emb = tune_embedding_threshold(d, periods["dev"])
    methods = {
        "exact_keys": lambda c: c.exact_key_match,
        "embedding_only": lambda c: c.embedding_sim >= t_emb,
        "fuzzy_score": lambda c: c.match_score >= d.auto_match_score,
        "pipeline": lambda c: c.auto_match | (c.needs_judgement & c.same_person.fillna(False).astype(bool)),
    }
    goldens = {name: resolve(d.signups, d.candidates, fn) for name, fn in methods.items()}

    # Independent re-derivation: the Python resolution of the pipeline rule must equal the SQL table.
    sql = dict(zip(d.resolution.signup_id, d.resolution.golden_customer_key.astype(int), strict=True))
    diff = [k for k in sql if sql[k] != goldens["pipeline"][k]]

    report = {
        "prompt_version": current_version("er"),
        "thresholds": {"auto_match_score": d.auto_match_score, "embedding_only_similarity": t_emb},
        "pipeline_vs_sql_differences": len(diff),
        "judge": judge_quality(d),
        "methods": {name: {p: score(sig, goldens[name]) for p, sig in periods.items()} for name in methods},
    }
    METRICS.parent.mkdir(exist_ok=True)
    METRICS.write_text(json.dumps(report, indent=2) + "\n")

    print(f"pipeline re-derived in Python vs AI.AI_SIGNUP_RESOLUTION: {len(diff)} differences")
    print(f"judge on {report['judge']['pairs']} band pairs: {report['judge']}")
    cols = ["accuracy", "link_precision", "link_recall", "wrong_links", "new_customer_accuracy", "repeat_pair_recall"]
    for p in periods:
        print(f"\n{p} ({len(periods[p])} sign-ups)")
        print(f"  {'method':<15}" + "".join(f"{c:>22}" for c in cols))
        for name in methods:
            m = report["methods"][name][p]
            print(f"  {name:<15}" + "".join(f"{m[c]:>22}" for c in cols))
    if args.save_baseline:
        BASELINE.write_text(json.dumps(report, indent=2) + "\n")
        print(f"\nbaseline saved to {BASELINE}")
    if args.check:
        worse = gate(report, json.loads(BASELINE.read_text()))
        print("\ngate: " + ("PASS" if not worse else "FAIL " + "; ".join(worse)))
        if worse:
            raise SystemExit(1)
    print("\ntest accuracy by case:")
    for name in methods:
        print(f"  {name:<15} {report['methods'][name]['test']['accuracy_by_case']}")


if __name__ == "__main__":
    main()
