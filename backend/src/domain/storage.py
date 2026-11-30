from contextlib import contextmanager

from sqlalchemy import Connection, text

from .inputs import Cohort


@contextmanager
def staging(connection: Connection):
    created = []
    definitions = {
        "return_causes": """
            receipt_id VARCHAR(24) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
            reason VARCHAR(24) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
            period VARCHAR(8) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
            quantity INT NOT NULL,
            KEY reason_period_idx (reason, period)
        """,
        "ds_sketch_cells": """
            period VARCHAR(8) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
            desk VARCHAR(24) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
            counter_row TINYINT NOT NULL, counter_column SMALLINT NOT NULL, tally INT NOT NULL,
            PRIMARY KEY (period, desk, counter_row, counter_column)
        """,
    }
    try:
        for name, ddl in definitions.items():
            connection.execute(text(f"CREATE TEMPORARY TABLE {name} ({ddl}) ENGINE=InnoDB"))
            created.append(name)
        yield
    finally:
        for name in reversed(created):
            try:
                connection.execute(text(f"DROP TEMPORARY TABLE {name}"))
            except Exception:
                connection.invalidate()
                raise


def stage(connection: Connection, cohort: Cohort, sketch: list[list[int]]) -> None:
    connection.execute(text(
        "INSERT INTO return_causes (receipt_id, reason, period, quantity) "
        "VALUES (:receipt_id, :reason, :period, :quantity)"
    ), [{**receipt.model_dump(), "period": cohort.period} for receipt in cohort.receipts])
    cells = [
        {"period": cohort.period, "desk": cohort.desk, "row": row, "column": column, "tally": tally}
        for row, counters in enumerate(sketch) for column, tally in enumerate(counters) if tally
    ]
    connection.execute(text(
        "INSERT INTO ds_sketch_cells (period, desk, counter_row, counter_column, tally) "
        "VALUES (:period, :desk, :row, :column, :tally)"
    ), cells)
