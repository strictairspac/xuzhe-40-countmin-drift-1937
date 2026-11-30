from sqlalchemy import Connection, bindparam, text


def totals(connection: Connection, reasons: list[str]) -> dict[str, dict[str, int]]:
    counts = {reason: {"baseline": 0, "current": 0} for reason in reasons}
    if not reasons:
        return counts
    statement = text(
        "SELECT reason, period, SUM(quantity) FROM return_causes "
        "WHERE reason IN :reasons GROUP BY reason, period"
    ).bindparams(bindparam("reasons", expanding=True))
    for reason, period, count in connection.execute(statement, {"reasons": reasons}):
        counts[reason][period] = int(count)
    return counts


def full_reference(connection: Connection, minimum_count: int, increase: int) -> list:
    # MariaDB/MySQL temporary tables cannot be reopened by self-joins in one statement.
    reference = text("""
        SELECT reason, SUM(IF(period='current', quantity, 0)) AS current_count,
               SUM(IF(period='baseline', quantity, 0)) AS baseline_count
        FROM return_causes
        GROUP BY reason
        HAVING current_count >= :minimum_count AND current_count - baseline_count >= :increase
        ORDER BY current_count - baseline_count DESC, current_count DESC, reason
    """)
    return [
        (reason, int(current), int(baseline))
        for reason, current, baseline in connection.execute(
            reference, {"minimum_count": minimum_count, "increase": increase}
        )
    ]
