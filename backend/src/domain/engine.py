from sqlalchemy import Engine

from . import exact, storage
from .inputs import CompactPayload, apply_overrides, parse_payload, views
from .merge import merged
from .nomination import review
from .sketch import Grid, build, estimate, fingerprint


def compute(raw_payload: dict, db: Engine, overrides: dict | None = None) -> dict:
    payload = apply_overrides(parse_payload(raw_payload), overrides)
    grid = Grid(payload.width, payload.depth, payload.hash_seed)
    quantities = {"baseline": 0, "current": 0}
    codes = set()
    cohorts = []
    shards = sorted(views(payload), key=lambda item: (item.period, item.desk))
    with db.begin() as connection, storage.staging(connection):
        for view in shards:
            records = [(item.reason, item.quantity) for item in view.items]
            sketch = build(grid, records)
            storage.stage(connection, view, sketch)
            total = sum(item.quantity for item in view.items)
            quantities[view.period] += total
            codes.update(item.reason for item in view.items)
            cohorts.append({
                "period": view.period, "desk": view.desk, "receipts": view.receipt_count,
                "quantity": total, "sketch_digest": fingerprint(sketch),
            })
        matrix = merged(connection, grid, quantities)
        nominations = []
        for code in sorted(codes):
            current = estimate(grid, matrix["current"], code)
            if current >= payload.minimum_count:
                nominations.append({
                    "reason": code, "estimated_current": current,
                    "estimated_baseline": estimate(grid, matrix["baseline"], code),
                })
        counts = exact.totals(connection, [item["reason"] for item in nominations])
        reviewed = review(nominations, counts, payload.minimum_count, payload.minimum_increase)
        handoff = [item for item in reviewed if item["status"] == "send_to_maintenance"]
        reference = exact.full_reference(connection, payload.minimum_count, payload.minimum_increase)
        if [(item["reason"], item["current"], item["baseline"]) for item in handoff] != reference:
            raise RuntimeError("高频增长交接与全量核对不一致")
    return {
        "cohorts": cohorts, "width": grid.width, "depth": grid.depth, "hash_seed": grid.seed,
        "thresholds": {
            "minimum_count": payload.minimum_count,
            "minimum_increase": payload.minimum_increase,
        },
        "compacted_source": isinstance(payload, CompactPayload),
        "merged": {period: {"quantity": quantities[period], "sketch_digest": fingerprint(buckets)}
                   for period, buckets in matrix.items()},
        "reason_codes": len(codes), "nomination_count": len(nominations),
        "nominations": reviewed, "handoff": handoff, "matches_full_exact_reference": True,
    }
