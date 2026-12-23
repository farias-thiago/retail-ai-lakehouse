import pytest

from retail_lakehouse.load import SchemaDriftError, check_schema


class FakeCursor:
    def __init__(self, file_columns, table_columns):
        self.results = [[(c,) for c in file_columns], [(c,) for c in table_columns]]

    def execute(self, *_):
        self.current = self.results.pop(0)

    def fetchall(self):
        return self.current


def test_new_column_in_a_file_fails_the_load():
    cur = FakeCursor(["CUSTOMER_KEY", "LOYALTY_TIER"], ["CUSTOMER_KEY", "_SOURCE_FILE"])
    with pytest.raises(SchemaDriftError, match="LOYALTY_TIER"):
        check_schema(cur, "customer_changes", "batches/2024-01-02/customer_changes.parquet")


def test_file_with_fewer_columns_is_fine():
    check_schema(FakeCursor(["CUSTOMER_KEY"], ["CUSTOMER_KEY", "SURNAME"]), "customer_changes", "x.parquet")
