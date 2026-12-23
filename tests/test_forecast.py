import numpy as np
import pandas as pd

from retail_lakehouse import forecast as fc


def _sales():
    days = pd.date_range("2021-01-04", "2023-12-27", freq="D")  # ends on a Wednesday: a partial last week
    rng = np.random.default_rng(1)
    rows = []
    for country, category in [("DE", "Audio"), ("US", "Audio"), ("--", "Computers")]:
        for d in days:
            rows.append((d, int(rng.poisson(5 + 3 * np.sin(d.dayofyear / 58))), country, category))
    return pd.DataFrame(rows, columns=["order_date", "quantity", "country_code", "category_name"])


def test_weekly_series_drops_the_partial_last_week_and_maps_regions():
    df = fc.weekly_series(_sales())
    assert df["week"].max() == pd.Timestamp("2023-12-18")  # the week of 12-25 is incomplete
    assert set(df["region"]) == {"EU", "NA", "ONLINE"}
    assert (df.groupby("series")["week"].count() == df["week"].nunique()).all()


def test_features_only_use_data_known_eight_weeks_before():
    df = fc.weekly_series(_sales())
    target_week = df["week"].max()
    base = fc.add_features(df)
    changed = df.copy()
    recent = changed["week"] > target_week - pd.Timedelta(weeks=fc.HORIZON)
    changed.loc[recent, "units"] = changed.loc[recent, "units"] * 10 + 999  # the 7 weeks before and the week itself
    after = fc.add_features(changed)
    cols = [c for c in fc.FEATURES if c != "series_code"]
    a = base[base["week"] == target_week][cols].reset_index(drop=True)
    b = after[after["week"] == target_week][cols].reset_index(drop=True)
    pd.testing.assert_frame_equal(a, b)


def test_wape():
    assert fc.wape(pd.Series([10, 10]), pd.Series([12, 8])) == 0.2


def test_forecast_ahead_covers_every_series_for_the_horizon():
    df = fc.weekly_series(_sales())
    out = fc.forecast_ahead(df)
    assert len(out) == df["series"].nunique() * fc.HORIZON
    assert out["week"].min() == df["week"].max() + pd.Timedelta(weeks=1)
    assert (out["forecast_units"] >= 0).all()
