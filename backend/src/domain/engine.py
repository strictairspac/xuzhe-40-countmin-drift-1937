from sqlalchemy import Engine

from . import exact, storage
from .inputs import Payload
from .merge import merged
from .nomination import review
from .sketch import Grid, build, estimate, fingerprint


def compute(payload: Payload, db: Engine) -> dict:
    grid = Grid(payload.width, payload.depth, payload.hash_seed)
    quantities = {"baseline": 0, "current": 0}
    codes = set()
    cohorts = []
    with db.begin() as connection, storage.staging(connection):
        for cohort in sorted(payload.cohorts, key=lambda item: (item.period, item.desk)):
            records = [(row.reason, row.quantity) for row in cohort.receipts]
            sketch = build(grid, records)
            storage.stage(connection, cohort, sketch)
            total = sum(row.quantity for row in cohort.receipts)
            quantities[cohort.period] += total
            codes.update(row.reason for row in cohort.receipts)
            cohorts.append({
                "period": cohort.period, "desk": cohort.desk, "receipts": len(cohort.receipts),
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
        handoff = [
            item for item in reviewed if item["status"] == "send_to_maintenance"
        ]
        reference = exact.full_reference(connection, payload.minimum_count, payload.minimum_increase)
        if [(item["reason"], item["current"], item["baseline"]) for item in handoff] != reference:
            raise RuntimeError("高频增长交接与全量核对不一致")
    return {
        "cohorts": cohorts, "width": grid.width, "depth": grid.depth, "hash_seed": grid.seed,
        "merged": {period: {"quantity": quantities[period], "sketch_digest": fingerprint(buckets)}
                   for period, buckets in matrix.items()},
        "reason_codes": len(codes), "nomination_count": len(nominations),
        "nominations": reviewed, "handoff": handoff, "matches_full_exact_reference": True,
    }
