from sqlalchemy import Connection, text

from .sketch import Grid


def merged(connection: Connection, grid: Grid, expected_totals: dict[str, int]) -> dict[str, list[list[int]]]:
    buckets = {period: grid.empty() for period in ("baseline", "current")}
    rows = connection.execute(text(
        "SELECT period, counter_row, counter_column, SUM(tally) "
        "FROM ds_sketch_cells GROUP BY period, counter_row, counter_column"
    ))
    for period, row, column, tally in rows:
        buckets[period][row][column] = int(tally)
    for period, matrix in buckets.items():
        if any(sum(row) != expected_totals[period] for row in matrix):
            raise RuntimeError("合并后的每行必须守恒件数")
    return buckets
