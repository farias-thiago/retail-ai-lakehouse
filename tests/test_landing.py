from datetime import date

import duckdb
import pytest

from retail_lakehouse.landing import build_landing, snake


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("CustomerKey", "customer_key"),
        ("DT", "dt"),
        ("FromCurrency", "from_currency"),
        ("YearMonthShort", "year_month_short"),
        ("DayofWeek", "dayof_week"),
        ("ZipCode", "zip_code"),
    ],
)
def test_snake(raw, expected):
    assert snake(raw) == expected


@pytest.fixture
def source(tmp_path):
    con = duckdb.connect()
    src = tmp_path / "src"
    src.mkdir()
    con.execute(f"copy (select 1 as CustomerKey, 'Ann' as GivenName) to '{src}/customer.parquet' (format parquet)")
    for t in ["product", "store", "currencyexchange", "date"]:
        con.execute(f"copy (select 1 as SomeKey) to '{src}/{t}.parquet' (format parquet)")
    con.execute(
        f"""copy (select * from (values (10, 1, timestamp '2023-12-31'), (11, 1, timestamp '2024-01-01'),
                                   (12, 1, timestamp '2024-01-01'), (13, 1, timestamp '2024-01-03'))
                  t(OrderKey, CustomerKey, DT)) to '{src}/orders.parquet' (format parquet)"""
    )
    con.execute(
        f"""copy (select * from (values (10, 1), (10, 2), (11, 1), (12, 1), (13, 1), (13, 2), (13, 3))
                  t(OrderKey, RowNumber)) to '{src}/orderrows.parquet' (format parquet)"""
    )
    return src


def test_split_conserves_every_row(source, tmp_path):
    entries = build_landing(source, tmp_path / "landing", cutoff=date(2023, 12, 31))
    rows = {(e.table, e.kind, e.batch_date): e.rows for e in entries}
    assert rows[("orders", "seed", None)] == 1
    assert rows[("order_rows", "seed", None)] == 2
    assert rows[("orders", "batch", "2024-01-01")] == 2
    assert rows[("order_rows", "batch", "2024-01-03")] == 3
    assert sum(e.rows for e in entries if e.table == "orders") == 4
    assert sum(e.rows for e in entries if e.table == "order_rows") == 7
    # No batch for a day without orders.
    assert not any(e.batch_date == "2024-01-02" for e in entries)


def test_columns_are_snake_case(source, tmp_path):
    build_landing(source, tmp_path / "landing", cutoff=date(2023, 12, 31))
    path = tmp_path / "landing/seed/customer/customer.parquet"
    cols = [r[0] for r in duckdb.connect().execute(f"describe select * from '{path}'").fetchall()]
    assert cols == ["customer_key", "given_name"]
