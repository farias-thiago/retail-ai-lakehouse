"""Weekly demand forecast per store region x product category, eight weeks ahead.

Pure pandas + LightGBM, so the same code runs in tests, on a laptop and in the Fabric notebook (fabric/deploy.py
inlines this file into nb_demand_forecast).

Every feature is known HORIZON weeks before the week it predicts (lags of 8 weeks and more, the same week last year),
so the backtest scores real eight-week-ahead forecasts. Models:
    seasonal_naive    the same week one year earlier
    moving_average    the mean of the 4 weeks that end HORIZON weeks before
    lightgbm          one global model over all series, on the lag, seasonal and calendar features
Backtest: the last HOLDOUT complete weeks are held out (out of time); WAPE and bias per model and series.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

HORIZON = 8
HOLDOUT = 26
REGION_BY_COUNTRY = {"DE": "EU", "FR": "EU", "GB": "EU", "IT": "EU", "NL": "EU", "US": "NA", "CA": "NA", "AU": "APAC"}
FEATURES = [
    "lag_8",
    "lag_9",
    "lag_12",
    "lag_52",
    "ma4_lag8",
    "ma13_lag8",
    "yoy_ratio",
    "week_of_year",
    "month",
    "series_code",
]


def weekly_series(sales: pd.DataFrame) -> pd.DataFrame:
    """sales: order_date, quantity, country_code, category_name -> one row per series and complete week."""
    s = sales.assign(
        region=sales["country_code"].map(REGION_BY_COUNTRY).fillna("ONLINE"),
        week=pd.to_datetime(sales["order_date"]).dt.to_period("W-SUN").dt.start_time,
    )
    last_day = pd.to_datetime(sales["order_date"]).max()
    last_complete = (last_day + pd.Timedelta(days=1)).to_period("W-SUN").start_time - pd.Timedelta(weeks=1)
    s = s[s["week"] <= last_complete]
    y = s.groupby(["region", "category_name", "week"], as_index=False)["quantity"].sum()
    # Every series gets every week (a week without sales is a zero, not a gap).
    weeks = pd.date_range(y["week"].min(), y["week"].max(), freq="W-MON")
    grid = pd.MultiIndex.from_product(
        [y[["region", "category_name"]].drop_duplicates().itertuples(index=False, name=None), weeks]
    )
    full = pd.DataFrame([(r, c, w) for (r, c), w in grid], columns=["region", "category_name", "week"])
    out = full.merge(y, on=["region", "category_name", "week"], how="left").fillna({"quantity": 0})
    out["series"] = out["region"] + " | " + out["category_name"]
    return out.rename(columns={"quantity": "units"}).sort_values(["series", "week"]).reset_index(drop=True)


def add_features(df: pd.DataFrame) -> pd.DataFrame:
    df = df.sort_values(["series", "week"]).copy()
    g = df.groupby("series")["units"]
    for lag in (8, 9, 12, 52):
        df[f"lag_{lag}"] = g.shift(lag)
    df["ma4_lag8"] = g.transform(lambda x: x.shift(HORIZON).rolling(4).mean())
    df["ma13_lag8"] = g.transform(lambda x: x.shift(HORIZON).rolling(13).mean())
    # Trend: the last known quarter against the same quarter a year before it.
    prior = g.transform(lambda x: x.shift(HORIZON + 52).rolling(13).mean())
    df["yoy_ratio"] = (df["ma13_lag8"] / prior.replace(0, np.nan)).clip(0, 3)
    df["week_of_year"] = df["week"].dt.isocalendar().week.astype(int)
    df["month"] = df["week"].dt.month
    df["series_code"] = df["series"].astype("category").cat.codes
    return df


def predict(train: pd.DataFrame, test: pd.DataFrame, seed: int = 7) -> pd.DataFrame:
    import lightgbm as lgb  # noqa: PLC0415 (only needed when fitting)

    fit = train.dropna(subset=["lag_52"])
    model = lgb.LGBMRegressor(
        objective="tweedie",
        n_estimators=400,
        learning_rate=0.03,
        num_leaves=31,
        min_child_samples=20,
        subsample=0.8,
        subsample_freq=1,
        colsample_bytree=0.8,
        random_state=seed,
        verbose=-1,
    )
    model.fit(fit[FEATURES], fit["units"], categorical_feature=["series_code"])
    out = test.copy()
    out["lightgbm"] = np.clip(model.predict(test[FEATURES]), 0, None)
    out["seasonal_naive"] = test["lag_52"]
    out["moving_average"] = test["ma4_lag8"]
    return out


def wape(actual: pd.Series, forecast: pd.Series) -> float:
    return float(np.abs(actual - forecast).sum() / max(actual.abs().sum(), 1e-9))


def backtest(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    feats = add_features(df)
    cutoff = feats["week"].max() - pd.Timedelta(weeks=HOLDOUT - 1)
    result = predict(feats[feats["week"] < cutoff], feats[feats["week"] >= cutoff])
    rows = []
    for model in ("lightgbm", "seasonal_naive", "moving_average"):
        for series, g in [("ALL", result), *result.groupby("series")]:
            rows.append(
                {
                    "model": model,
                    "series": series,
                    "weeks": int(g["week"].nunique()),
                    "wape": round(wape(g["units"], g[model]), 4),
                    "bias": round(float((g[model].sum() - g["units"].sum()) / max(g["units"].sum(), 1e-9)), 4),
                }
            )
    return result, pd.DataFrame(rows)


def forecast_ahead(df: pd.DataFrame) -> pd.DataFrame:
    """Train on everything, then forecast the HORIZON weeks after the last complete week."""
    last = df["week"].max()
    future_weeks = pd.date_range(last + pd.Timedelta(weeks=1), periods=HORIZON, freq="W-MON")
    future = pd.DataFrame(
        [(s, w) for s in df["series"].unique() for w in future_weeks], columns=["series", "week"]
    ).merge(df[["series", "region", "category_name"]].drop_duplicates(), on="series")
    both = add_features(pd.concat([df, future.assign(units=np.nan)], ignore_index=True))
    out = predict(both[both["week"] <= last], both[both["week"] > last])
    return out[["series", "region", "category_name", "week", "lightgbm", "seasonal_naive"]].rename(
        columns={"lightgbm": "forecast_units", "seasonal_naive": "seasonal_naive_units"}
    )
