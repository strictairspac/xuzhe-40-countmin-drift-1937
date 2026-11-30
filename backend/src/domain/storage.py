from contextlib import contextmanager

from sqlalchemy import Connection, bindparam, text

from .inputs import View
from .sketch import Grid


@contextmanager
def staging(connection: Connection):
    created = []
    definitions = {
        "return_causes": """
            receipt_id VARCHAR(24) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
            reason VARCHAR(24) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
            period VARCHAR(8) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
            desk VARCHAR(24) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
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


def _synthetic_id(view: View, index: int) -> str:
    from hashlib import blake2s

    digest = blake2s(f"{view.period}|{view.desk}|{index}".encode(), digest_size=8).digest()
    return "~" + digest.hex()


def stage(connection: Connection, view: View, sketch: list[list[int]] | None = None) -> None:
    _, offset = 0, 0
    values = []
    for index, item in enumerate(view.items):
        values.append({
            "receipt_id": item.receipt_id or _synthetic_id(view, index),
            "reason": item.reason, "period": view.period, "desk": view.desk,
            "quantity": item.quantity,
        })
    connection.execute(text(
        "INSERT INTO return_causes (receipt_id, reason, period, desk, quantity) "
        "VALUES (:receipt_id, :reason, :period, :desk, :quantity)"
    ), values)
    if sketch is None:
        return
    cells = [
        {"period": view.period, "desk": view.desk, "row": row, "column": column, "tally": tally}
        for row, counters in enumerate(sketch) for column, tally in enumerate(counters) if tally
    ]
    connection.execute(text(
        "INSERT INTO ds_sketch_cells (period, desk, counter_row, counter_column, tally) "
        "VALUES (:period, :desk, :row, :column, :tally)"
    ), cells)


def ledger(connection: Connection, periods: list[str]) -> dict[tuple[str, str, str], dict[str, int]]:
    """Independent SQL rollup by (window, desk, reason) over the staged rows."""

    statement = text(
        "SELECT period, desk, reason, SUM(quantity), COUNT(*) FROM return_causes "
        "WHERE period IN :periods GROUP BY period, desk, reason"
    ).bindparams(bindparam("periods", expanding=True))
    rows = {}
    for period, desk, reason, quantity, receipt_count in connection.execute(
        statement, {"periods": periods}
    ):
        rows[(period, desk, reason)] = {
            "quantity": int(quantity), "receipt_count": int(receipt_count),
        }
    return rows


def reference(connection: Connection, minimum_count: int, increase: int) -> list:
    return [
        (reason, int(current), int(baseline))
        for reason, current, baseline in connection.execute(text(
            "SELECT reason, "
            "SUM(IF(period='current', quantity, 0)) AS current_count, "
            "SUM(IF(period='baseline', quantity, 0)) AS baseline_count "
            "FROM return_causes GROUP BY reason "
            "HAVING SUM(IF(period='current', quantity, 0)) >= :minimum_count "
            "AND SUM(IF(period='current', quantity, 0)) - SUM(IF(period='baseline', quantity, 0)) >= :increase "
            "ORDER BY SUM(IF(period='current', quantity, 0)) - SUM(IF(period='baseline', quantity, 0)) DESC, "
            "SUM(IF(period='current', quantity, 0)) DESC, reason"
        ), {"minimum_count": minimum_count, "increase": increase})
    ]
