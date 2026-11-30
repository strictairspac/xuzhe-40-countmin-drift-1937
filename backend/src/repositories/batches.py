from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.config import RECEIPT_RETENTION_MS
from src.constants import Action
from src.database import engine
from src.domain.inputs import Payload, compact, parse_payload, rollup
from src.encoding import checksum, new_id, now_ms
from src.models import batch_aggregates, batch_purges, inputs
from src.repositories.audit import record


def _aggregate_rows(batch_id: str, payload: Payload) -> list[dict]:
    return [
        {"input_id": batch_id, "period": period, "desk": desk, "reason": reason,
         "quantity": entry["quantity"], "receipt_count": entry["receipt_count"]}
        for (period, desk, reason), entry in rollup(payload).items()
    ]


def record_aggregates(connection, batch_id: str, payload: Payload) -> None:
    """Freeze the per (window, desk, code) ledger so the cleanup has an
    independent baseline to reconcile the live receipts against."""

    connection.execute(batch_aggregates.insert(), _aggregate_rows(batch_id, payload))


def create_batch(label: str, payload: dict, owner: str):
    row = {
        "id": new_id(), "label": label, "owner": owner, "payload": payload,
        "checksum": checksum(payload), "is_demo": False, "created_at_ms": now_ms(),
    }
    parsed = parse_payload(payload)
    with engine.begin() as connection:
        connection.execute(inputs.insert().values(**row))
        if isinstance(parsed, Payload):
            record_aggregates(connection, row["id"], parsed)
        record(connection, owner, Action.NEW_INPUT, row["id"])
    return row


def read_batch(batch_id: str):
    with engine.connect() as connection:
        row = connection.execute(select(inputs).where(inputs.c.id == batch_id)).mappings().first()
        return dict(row) if row else None


def list_batches(limit: int, offset: int):
    columns = [column for column in inputs.c if column.name != "payload"]
    query = select(*columns).order_by(inputs.c.created_at_ms.desc(), inputs.c.id.desc())
    with engine.connect() as connection:
        return [dict(row) for row in connection.execute(query.limit(limit).offset(offset)).mappings()]


def compact_candidate(batch_id: str):
    """Read the batch that the cleanup should examine, with its aggregate ledger."""

    with engine.connect() as connection:
        row = connection.execute(
            select(inputs).where(inputs.c.id == batch_id)
        ).mappings().first()
        if row is None:
            return None
        aggregates = {
            (item["period"], item["desk"], item["reason"]): {
                "quantity": item["quantity"], "receipt_count": item["receipt_count"],
            }
            for item in connection.execute(
                select(batch_aggregates).where(batch_aggregates.c.input_id == batch_id)
            ).mappings()
        }
        purged = connection.execute(
            select(batch_purges).where(batch_purges.c.input_id == batch_id)
        ).mappings().first()
        return dict(row), aggregates, (dict(purged) if purged else None)


def _baseline(connection, batch_id: str) -> dict | None:
    rows = connection.execute(
        select(batch_aggregates).where(batch_aggregates.c.input_id == batch_id)
    ).mappings().all()
    if not rows:
        return None
    return {
        (item["period"], item["desk"], item["reason"]): {
            "quantity": item["quantity"], "receipt_count": item["receipt_count"],
        }
        for item in rows
    }


def purge(batch_id: str, *, expected_checksum: str | None, as_of_ms: int) -> dict:
    """Atomically verify, compact and drop receipts for one expired batch.

    Reconciliation runs before anything is removed: the frozen aggregate ledger
    written at save time is compared cell by cell against the live receipt
    rollup, and a batch whose totals disagree keeps its receipts. The swap of
    payload plus purge record happens in one row-locked transaction, so a retry
    after an interruption either redoes the whole step or reports the batch as
    already compacted instead of counting receipts twice. Evidence from earlier
    runs lives in its own table and is never touched.
    """

    with engine.begin() as connection:
        locked = connection.execute(
            select(inputs).where(inputs.c.id == batch_id).with_for_update()
        ).mappings().first()
        if locked is None:
            return {"found": False}
        already = connection.execute(
            select(batch_purges).where(batch_purges.c.input_id == batch_id)
        ).mappings().first()
        if already is not None:
            return {"found": True, "already_compacted": True, "purge": dict(already)}

        payload = parse_payload(locked["payload"])
        checksum_now = checksum(locked["payload"])
        if expected_checksum is not None and expected_checksum != checksum_now:
            return {"found": True, "conflict": "checksum_mismatch"}

        if not isinstance(payload, Payload):
            if checksum_now != locked["checksum"] or _baseline(connection, batch_id) is None:
                return {"found": True, "conflict": "compacted_snapshot_inconsistent"}
            compacted = payload
            baseline = _baseline(connection, batch_id)
        else:
            baseline = _baseline(connection, batch_id)
            actual = rollup(payload)
            if baseline is None or actual != baseline:
                return {"found": True, "conflict": "reconciliation_mismatch",
                        "baseline_rows": len(baseline or {}), "observed_rows": len(actual)}
            compacted = compact(payload)

        compacted_payload = compacted.model_dump(mode="json")
        compacted_checksum = checksum(compacted_payload)
        statement = (
            inputs.update()
            .where(inputs.c.id == batch_id, inputs.c.checksum == checksum_now)
            .values(payload=compacted_payload, checksum=compacted_checksum)
        )
        if connection.execute(statement).rowcount != 1:
            raise IntegrityError("concurrent compaction", None, Exception("checksum moved"))
        removed = sum(entry["receipt_count"] for entry in baseline.values())
        connection.execute(
            batch_purges.insert().values(
                input_id=batch_id, purged_at_ms=as_of_ms, source_checksum=checksum_now,
                compacted_checksum=compacted_checksum,
                receipts_removed=removed, reason_rows=len(baseline),
            )
        )
        record(connection, locked["owner"], Action.PURGE, batch_id)
        return {"found": True, "compacted": True, "purge": {
            "input_id": batch_id, "source_checksum": checksum_now,
            "compacted_checksum": compacted_checksum,
            "receipts_removed": removed, "reason_rows": len(baseline),
        }}


def expired(limit: int, as_of_ms: int) -> list[dict]:
    cutoff = as_of_ms - RECEIPT_RETENTION_MS
    query = (
        select(inputs.c.id, inputs.c.label, inputs.c.owner, inputs.c.checksum, inputs.c.created_at_ms)
        .where(inputs.c.created_at_ms <= cutoff)
        .order_by(inputs.c.created_at_ms, inputs.c.id)
    )
    with engine.connect() as connection:
        rows = connection.execute(query.limit(limit)).mappings()
        return [dict(row) for row in rows]
