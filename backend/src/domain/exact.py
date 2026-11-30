from sqlalchemy import Connection

from . import storage


def totals(connection: Connection, reasons: list[str]) -> dict[str, dict[str, int]]:
    counts = {reason: {"baseline": 0, "current": 0} for reason in reasons}
    if not reasons:
        return counts
    ledger = storage.ledger(connection, ["baseline", "current"])
    for (period, _desk, reason), entry in ledger.items():
        if reason in counts:
            counts[reason][period] += entry["quantity"]
    return counts


def full_reference(connection: Connection, minimum_count: int, increase: int) -> list:
    # Independent SQL over every (window, desk, code) cell, rolled up to code.
    return storage.reference(connection, minimum_count, increase)
