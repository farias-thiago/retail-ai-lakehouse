import pytest

from retail_lakehouse.load import SchemaDriftError, check_schema


class FakeCursor:
    """Answers the two schema queries (the file's columns with their types, then the table's columns) and records
    every statement after them."""

    def __init__(self, file_columns, table_columns):
        types = file_columns if isinstance(file_columns, dict) else dict.fromkeys(file_columns, "TEXT")
        self.results = [list(types.items()), [(c,) for c in table_columns]]
        self.statements = []

    def execute(self, sql, params=None):
        self.statements.append((sql, params))
        self.current = self.results.pop(0) if self.results else []

    def fetchall(self):
        return self.current


def test_new_column_in_a_file_fails_the_load():
    cur = FakeCursor(["CUSTOMER_KEY", "LOYALTY_TIER"], ["CUSTOMER_KEY", "_SOURCE_FILE"])
    with pytest.raises(SchemaDriftError, match="LOYALTY_TIER"):
        check_schema(cur, "customer_changes", "batches/2024-01-02/customer_changes.parquet")
    assert len(cur.statements) == 2  # nothing was altered


def test_file_with_fewer_columns_is_fine():
    check_schema(FakeCursor(["CUSTOMER_KEY"], ["CUSTOMER_KEY", "SURNAME"]), "customer_changes", "x.parquet")


def test_allowed_new_column_is_added_with_the_file_type_and_recorded():
    cur = FakeCursor({"REVIEW_ID": "TEXT", "RATING": "NUMBER(38, 0)"}, ["REVIEW_ID", "_SOURCE_FILE"])
    added = check_schema(cur, "reviews", "batches/2024-04-21/reviews.parquet", allow_new_columns=True)
    assert added == [("RATING", "NUMBER(38, 0)")]
    alter, audit = cur.statements[2], cur.statements[3]
    assert alter[0].endswith("RAW.reviews add column RATING NUMBER(38, 0)")
    assert "OPS.SCHEMA_CHANGES" in audit[0]
    assert audit[1] == ("REVIEWS", "RATING", "NUMBER(38, 0)", "batches/2024-04-21/reviews.parquet")


def test_evolution_is_additive_only():
    # a column missing from the file is never dropped from the table, even when new columns are allowed
    cur = FakeCursor(["REVIEW_ID"], ["REVIEW_ID", "TEXT", "_SOURCE_FILE"])
    assert check_schema(cur, "reviews", "x.parquet", allow_new_columns=True) == []
    assert len(cur.statements) == 2
