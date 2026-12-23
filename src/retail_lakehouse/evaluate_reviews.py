"""Score review extraction and review-to-order matching against the ground truth.

Extraction (per review, only reviews already extracted are scored):
    language accuracy; aspects as (review, aspect) pairs: precision, recall, F1, and sentiment accuracy on the
    aspects found; order number and product mention exactness; grounding rate of everything the LLM returned.
    Baseline: Cortex AI_SENTIMENT with the five aspects as categories (an aspect counts as found when its sentiment
    is positive, negative or mixed; mixed is never the right sentiment here).
Matching: coverage (share of reviews matched), precision of the product and of the order line among matched
    reviews. Baseline: the customer's most recently delivered line before the review.

The grounding check is re-derived here from the raw LLM answers, independently of the SQL, and must agree.
Dev = January (prompt development), test = February to April.

    python -m retail_lakehouse.evaluate_reviews [--check] [--save-baseline]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from retail_lakehouse.prompts import current_version
from retail_lakehouse.sf import connect

TRUTH = Path("data/truth/reviews.parquet")
METRICS = Path("evals/reviews_metrics.json")
BASELINE = Path("evals/reviews_baseline.json")
DEV_END = pd.Timestamp("2024-02-01")
ASPECTS = ["quality", "delivery", "price", "packaging", "support"]
SENTIMENT = {"positive": "pos", "negative": "neg"}
HIGHER_IS_BETTER = [
    "language_accuracy",
    "aspect_f1",
    "aspect_sentiment_accuracy",
    "order_number_accuracy",
    "product_mention_accuracy",
    "grounding_rate",
    "match_coverage",
    "match_product_precision",
]

LOAD_SQL = {
    "reviews": """
        select i.review_id, i.review_ts, i.review_text, i.language as extracted_language, i.is_extracted,
               i.order_number, i.product_mention as extracted_mention,
               m.is_matched, m.is_order_matched, m.order_key as matched_order_key,
               m.product_key as matched_product_key, m.match_method,
               e.extracted::varchar as extracted, b.sentiment::varchar as baseline
        from AI.AI_REVIEW_INSIGHTS i
        join AI.AI_REVIEW_MATCHES m using (review_id)
        left join AI.AI_REVIEW_EXTRACTIONS e
          on e.extraction_key = i.extraction_key
        left join AI.AI_REVIEW_SENTIMENT_BASELINE b on b.text_hash = md5(i.review_text)
    """,
    "aspects": "select review_id, aspect, sentiment, evidence, grounded from AI.AI_REVIEW_ASPECTS",
    "naive": """
        select r.review_id, l.order_key, l.product_key
        from STAGING.STG_REVIEWS r
        join (select o.customer_key, o.order_key, o.delivery_date, x.product_key, x.line_number
              from STAGING.STG_ORDERS o join STAGING.STG_ORDER_ROWS x using (order_key)) l
          on l.customer_key = r.customer_key and l.delivery_date <= r.review_ts::date
        qualify row_number() over (partition by r.review_id
                                   order by l.delivery_date desc, l.order_key desc, l.line_number) = 1
    """,
}


def _lower(df: pd.DataFrame) -> pd.DataFrame:
    df.columns = [c.lower() for c in df.columns]
    return df


def load() -> dict[str, pd.DataFrame]:
    with connect(role="RETAIL_TRANSFORMER", warehouse="RETAIL_WH", database="RETAIL") as conn:
        cur = conn.cursor()
        data = {k: _lower(cur.execute(q).fetch_pandas_all()) for k, q in LOAD_SQL.items()}
    data["reviews"] = data["reviews"].merge(pd.read_parquet(TRUTH), on="review_id")
    return data


def norm(text: str) -> str:
    """Same normalization as the dbt macro norm_text: lower case, whitespace runs collapsed, trimmed."""
    return " ".join(text.lower().split())


def rederive_grounding(reviews: pd.DataFrame) -> pd.DataFrame:
    """Grounded aspects recomputed in Python from the raw answers (first answer per aspect, like the SQL)."""
    rows = []
    for r in reviews[reviews.extracted.notna()].itertuples():
        seen = set()
        for a in json.loads(r.extracted).get("aspects", []):
            if a["aspect"] in seen:
                continue
            seen.add(a["aspect"])
            ev = (a.get("evidence") or "").strip()
            rows.append((r.review_id, a["aspect"], bool(ev) and norm(ev) in norm(r.review_text)))
    return pd.DataFrame(rows, columns=["review_id", "aspect", "grounded"])


def _prf(found: set, truth: set) -> tuple[float, float, float]:
    tp = len(found & truth)
    p = tp / max(len(found), 1)
    r = tp / max(len(truth), 1)
    return round(p, 4), round(r, 4), round(2 * p * r / max(p + r, 1e-9), 4)


def truth_aspects(reviews: pd.DataFrame) -> dict[tuple, str]:
    out = {}
    for r in reviews.itertuples():
        for a in ASPECTS:
            s = getattr(r, f"aspect_{a}")
            if isinstance(s, str):
                out[(r.review_id, a)] = s
    return out


def llm_aspects(aspects: pd.DataFrame, ids: set) -> dict[tuple, str]:
    g = aspects[aspects.grounded & aspects.review_id.isin(ids)]
    return {(r.review_id, r.aspect): SENTIMENT.get(r.sentiment, r.sentiment) for r in g.itertuples()}


def baseline_aspects(reviews: pd.DataFrame) -> dict[tuple, str]:
    out = {}
    for r in reviews[reviews.baseline.notna()].itertuples():
        for c in json.loads(r.baseline)["categories"]:
            if c["name"] in ASPECTS and c["sentiment"] in ("positive", "negative", "mixed"):
                out[(r.review_id, c["name"])] = SENTIMENT.get(c["sentiment"], "mixed")
    return out


def aspect_metrics(found: dict, truth: dict) -> dict:
    p, r, f1 = _prf(set(found), set(truth))
    both = set(found) & set(truth)
    return {
        "aspect_precision": p,
        "aspect_recall": r,
        "aspect_f1": f1,
        "aspect_sentiment_accuracy": round(sum(found[k] == truth[k] for k in both) / max(len(both), 1), 4),
    }


def extraction_metrics(rv: pd.DataFrame, aspects: pd.DataFrame) -> dict:
    ids = set(rv.review_id)
    truth = {k: v for k, v in truth_aspects(rv).items() if k[0] in ids}
    mentioned = rv[rv.order_mentioned]
    named = rv[rv.product_text.notna()]
    extracted = aspects[aspects.review_id.isin(ids)]
    refs_given = rv.extracted.dropna().map(json.loads)
    refs = sum(bool(x.get("order_number")) + bool(x.get("product_mention")) for x in refs_given)
    refs_ok = int(rv.order_number.notna().sum() + rv.extracted_mention.notna().sum())
    return {
        "reviews": len(rv),
        "language_accuracy": round((rv.extracted_language == rv.language).mean(), 4),
        **aspect_metrics(llm_aspects(aspects, ids), truth),
        "order_number_accuracy": round((mentioned.order_number == mentioned.true_order_key).mean(), 4),
        "order_number_false_positives": int(rv[~rv.order_mentioned].order_number.notna().sum()),
        "product_mention_accuracy": round(
            (named.extracted_mention.fillna("").map(norm) == named.product_text.map(norm)).mean(), 4
        ),
        "product_mention_false_positives": int(rv[rv.product_text.isna()].extracted_mention.notna().sum()),
        "grounding_rate": round((int(extracted.grounded.sum()) + refs_ok) / max(len(extracted) + refs, 1), 4),
    }


def match_metrics(rv: pd.DataFrame, naive: pd.DataFrame) -> dict:
    m = rv[rv.is_matched]
    nv = rv[["review_id", "true_order_key", "true_product_key"]].merge(naive, on="review_id", how="left")
    return {
        "match_coverage": round(rv.is_matched.mean(), 4),
        "match_product_precision": round((m.matched_product_key == m.true_product_key).mean(), 4),
        "match_order_precision": round((m.matched_order_key == m.true_order_key).mean(), 4),
        "order_coverage": round(rv.is_order_matched.mean(), 4),
        "order_precision": round(
            (rv[rv.is_order_matched].matched_order_key == rv[rv.is_order_matched].true_order_key).mean(), 4
        ),
        "no_reference_reviews": int((~rv.order_mentioned & rv.product_text.isna()).sum()),
        "wrong_product_matches": int((m.matched_product_key != m.true_product_key).sum()),
        "naive_latest_line_product_accuracy": round((nv.product_key == nv.true_product_key).mean(), 4),
        "by_method": {
            k: {
                "reviews": len(g),
                "product_precision": round((g.matched_product_key == g.true_product_key).mean(), 4),
                "order_precision": round((g.matched_order_key == g.true_order_key).mean(), 4),
            }
            for k, g in rv.groupby("match_method")
        },
    }


def gate(report: dict, baseline: dict) -> list[str]:
    now, base = report["llm"]["test"], baseline["llm"]["test"]
    worse = [f"{m}: {now[m]} < {base[m]}" for m in HIGHER_IS_BETTER if now[m] < base[m]]
    if now["wrong_product_matches"] > base["wrong_product_matches"]:
        worse.append(f"wrong_product_matches: {now['wrong_product_matches']} > {base['wrong_product_matches']}")
    return worse


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--check", action="store_true")
    p.add_argument("--save-baseline", action="store_true")
    args = p.parse_args(argv)
    d = load()
    rv = d["reviews"]
    sql_g = d["aspects"][["review_id", "aspect", "grounded"]].sort_values(["review_id", "aspect"])
    py_g = rederive_grounding(rv).sort_values(["review_id", "aspect"])
    grounding_diff = len(
        sql_g.merge(py_g, on=["review_id", "aspect"], how="outer", indicator=True).query(
            "_merge != 'both' or grounded_x != grounded_y"
        )
    )
    periods = {"dev": rv[rv.review_ts < DEV_END], "test": rv[rv.review_ts >= DEV_END]}
    report = {
        "prompt_version": current_version("reviews"),
        "grounding_python_vs_sql_differences": grounding_diff,
        "llm": {},
        "ai_sentiment_baseline": {},
    }
    for name, all_rows in periods.items():
        rows = all_rows[all_rows.is_extracted]
        if rows.empty:
            continue
        report["llm"][name] = {**extraction_metrics(rows, d["aspects"]), **match_metrics(rows, d["naive"])}
        report["ai_sentiment_baseline"][name] = aspect_metrics(baseline_aspects(rows), truth_aspects(rows))
        report["llm"][name]["by_language"] = {
            lang: aspect_metrics(llm_aspects(d["aspects"], set(g.review_id)), truth_aspects(g))
            | {"reviews": len(g), "language_accuracy": round((g.extracted_language == g.language).mean(), 4)}
            for lang, g in rows.groupby("language")
        }
    METRICS.parent.mkdir(exist_ok=True)
    METRICS.write_text(json.dumps(report, indent=2) + "\n")

    print(f"grounding re-derived in Python vs SQL: {grounding_diff} differences")
    for name in report["llm"]:
        llm, base = report["llm"][name], report["ai_sentiment_baseline"][name]
        print(f"\n{name}: {llm['reviews']} reviews")
        for k, v in llm.items():
            if k not in ("by_language", "by_method", "reviews"):
                print(f"  {k:<36} {v}")
        print("  ai_sentiment baseline: " + ", ".join(f"{k} {v}" for k, v in base.items()))
        print("  matching by method: " + json.dumps(llm["by_method"]))
        for lang, m in llm["by_language"].items():
            print(f"  {lang}: " + ", ".join(f"{k} {v}" for k, v in m.items()))
    if args.save_baseline:
        BASELINE.write_text(json.dumps(report, indent=2) + "\n")
        print(f"\nbaseline saved to {BASELINE}")
    if args.check:
        worse = gate(report, json.loads(BASELINE.read_text()))
        print("\ngate: " + ("PASS" if not worse else "FAIL " + "; ".join(worse)))
        if worse:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
