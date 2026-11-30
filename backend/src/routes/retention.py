from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from src.encoding import now_ms
from src.repositories.batches import expired, purge
from src.security.access import is_admin


router = APIRouter(prefix="/api/retention", tags=["retention"])


class PurgeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input_id: str | None = Field(default=None, min_length=36, max_length=36)
    expected_checksum: str | None = Field(default=None, min_length=64, max_length=64)
    all_expired: bool = False


def _purge_or_fail(batch_id: str, expected_checksum: str | None):
    outcome = purge(batch_id, expected_checksum=expected_checksum, as_of_ms=now_ms())
    if not outcome["found"]:
        raise HTTPException(404, "Input batch not found")
    return outcome


@router.get("", dependencies=[Depends(is_admin)])
def pending(limit: int = Query(100, ge=1, le=500)):
    return {"items": expired(limit, now_ms()), "limit": limit}


@router.post("/purge", dependencies=[Depends(is_admin)])
def run_purge(body: PurgeRequest):
    if body.all_expired == (body.input_id is not None):
        raise HTTPException(422, "Specify exactly one of input_id or all_expired")
    if body.all_expired:
        items = expired(500, now_ms())
        outcomes = []
        for item in items:
            outcome = _purge_or_fail(item["id"], item["checksum"])
            outcomes.append(_summarize(item["id"], outcome))
        return {"purged": sum(1 for row in outcomes if row["status"] == "compacted"), "items": outcomes}
    outcome = _purge_or_fail(body.input_id, body.expected_checksum)
    return _summarize(body.input_id, outcome)


def _summarize(batch_id: str, outcome: dict) -> dict:
    if outcome.get("already_compacted"):
        purge_row = outcome["purge"]
        return {
            "input_id": batch_id, "status": "already_compacted",
            "purge": {
                "input_id": batch_id, "source_checksum": purge_row["source_checksum"],
                "compacted_checksum": purge_row["compacted_checksum"],
                "receipts_removed": purge_row["receipts_removed"],
                "reason_rows": purge_row["reason_rows"],
                "purged_at_ms": purge_row["purged_at_ms"],
            },
        }
    if outcome.get("conflict"):
        return {"input_id": batch_id, "status": "retained", "conflict": outcome["conflict"]}
    return {"input_id": batch_id, "status": "compacted", "purge": outcome["purge"]}
