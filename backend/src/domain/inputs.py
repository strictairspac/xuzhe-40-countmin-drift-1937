from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


Code = Annotated[str, Field(pattern=r"^[A-Z0-9][A-Z0-9_-]{0,23}$")]
Period = Literal["baseline", "current"]
# Same upper bounds as Payload so a compacted snapshot can always be replayed.
MAX_COUNT = 1_536_000


class StrictRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Receipt(StrictRecord):
    receipt_id: Code
    reason: Code
    quantity: int = Field(ge=1, le=1000)


class Cohort(StrictRecord):
    period: Period
    desk: Code
    receipts: list[Receipt] = Field(min_length=1, max_length=128)


class Payload(StrictRecord):
    cohorts: list[Cohort] = Field(min_length=1, max_length=12)
    width: int = Field(ge=2, le=128)
    depth: int = Field(ge=1, le=6)
    hash_seed: int = Field(ge=0, le=4_294_967_295)
    minimum_count: int = Field(ge=1, le=1_536_000)
    minimum_increase: int = Field(ge=1, le=1_536_000)

    @model_validator(mode="after")
    def ensure_disjoint(self) -> "Payload":
        cohort_keys = [(cohort.period, cohort.desk) for cohort in self.cohorts]
        if len(cohort_keys) != len(set(cohort_keys)):
            raise ValueError("同窗口柜台分片不得重复")
        receipts = [row.receipt_id for cohort in self.cohorts for row in cohort.receipts]
        if len(set(receipts)) != len(receipts):
            raise ValueError("借还流水号在所有窗口和柜台中必须唯一")
        if not any(cohort.period == "current" for cohort in self.cohorts):
            raise ValueError("至少提交一个本期柜台分片")
        reasons = {row.reason for cohort in self.cohorts for row in cohort.receipts}
        if len(reasons) > 64:
            raise ValueError("归因码目录最多 64 项")
        return self


class Aggregate(StrictRecord):
    """Retained total for one (window, desk, reason) after receipts expire."""

    reason: Code
    quantity: int = Field(ge=1, le=MAX_COUNT)
    receipt_count: int = Field(ge=1, le=MAX_COUNT)


class CompactCohort(StrictRecord):
    period: Period
    desk: Code
    totals: list[Aggregate] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def ensure_unique_reasons(self) -> "CompactCohort":
        reasons = [row.reason for row in self.totals]
        if len(reasons) != len(set(reasons)):
            raise ValueError("同柜台窗口的归因码不得重复")
        return self


class CompactPayload(StrictRecord):
    """Receipt-free snapshot produced by the month-end cleanup."""

    compacted: Literal[True]
    cohorts: list[CompactCohort] = Field(min_length=1, max_length=12)
    width: int = Field(ge=2, le=128)
    depth: int = Field(ge=1, le=6)
    hash_seed: int = Field(ge=0, le=4_294_967_295)
    minimum_count: int = Field(ge=1, le=1_536_000)
    minimum_increase: int = Field(ge=1, le=1_536_000)

    @model_validator(mode="after")
    def ensure_disjoint(self) -> "CompactPayload":
        cohort_keys = [(cohort.period, cohort.desk) for cohort in self.cohorts]
        if len(cohort_keys) != len(set(cohort_keys)):
            raise ValueError("同窗口柜台分片不得重复")
        if not any(cohort.period == "current" for cohort in self.cohorts):
            raise ValueError("至少提交一个本期柜台分片")
        reasons = {row.reason for cohort in self.cohorts for row in cohort.totals}
        if len(reasons) > 64:
            raise ValueError("归因码目录最多 64 项")
        return self


AnyPayload = Payload | CompactPayload


@dataclass(frozen=True)
class Item:
    """One staged row; receipt_id is None for compacted totals."""

    receipt_id: str | None
    reason: str
    quantity: int


@dataclass(frozen=True)
class View:
    """A (window, desk) shard expanded into stageable rows."""

    period: str
    desk: str
    items: tuple[Item, ...]
    receipt_count: int


def parse_payload(value: dict) -> AnyPayload:
    if value.get("compacted") is True:
        return CompactPayload.model_validate(value)
    return Payload.model_validate(value)


def apply_overrides(payload: AnyPayload, overrides: dict | None) -> AnyPayload:
    updates = {key: value for key, value in (overrides or {}).items() if value is not None}
    if not updates:
        return payload
    refreshed = payload.model_dump(mode="json") | updates
    return type(payload).model_validate(refreshed)


def views(payload: AnyPayload) -> list[View]:
    expanded = []
    if isinstance(payload, CompactPayload):
        for cohort in payload.cohorts:
            items = tuple(
                Item(None, row.reason, row.quantity) for row in cohort.totals
            )
            expanded.append(View(
                cohort.period, cohort.desk, items,
                sum(row.receipt_count for row in cohort.totals),
            ))
    else:
        for cohort in payload.cohorts:
            items = tuple(
                Item(row.receipt_id, row.reason, row.quantity) for row in cohort.receipts
            )
            expanded.append(View(cohort.period, cohort.desk, items, len(items)))
    return expanded


def rollup(payload: Payload) -> dict[tuple[str, str, str], dict[str, int]]:
    """Per (period, desk, reason) totals used as the retained ledger."""

    totals: dict[tuple[str, str, str], dict[str, int]] = {}
    for cohort in payload.cohorts:
        for row in cohort.receipts:
            key = (cohort.period, cohort.desk, row.reason)
            entry = totals.setdefault(key, {"quantity": 0, "receipt_count": 0})
            entry["quantity"] += row.quantity
            entry["receipt_count"] += 1
    return totals


def compact(payload: Payload) -> CompactPayload:
    """Drop receipt identities while keeping every exact window/desk/code total."""

    cohorts = []
    for cohort in sorted(payload.cohorts, key=lambda item: (item.period, item.desk)):
        grouped: dict[str, dict[str, int]] = {}
        for row in cohort.receipts:
            entry = grouped.setdefault(row.reason, {"quantity": 0, "receipt_count": 0})
            entry["quantity"] += row.quantity
            entry["receipt_count"] += 1
        cohorts.append({
            "period": cohort.period,
            "desk": cohort.desk,
            "totals": [
                {"reason": reason, "quantity": entry["quantity"],
                 "receipt_count": entry["receipt_count"]}
                for reason, entry in sorted(grouped.items())
            ],
        })
    return CompactPayload.model_validate({
        "compacted": True, "cohorts": cohorts,
        "width": payload.width, "depth": payload.depth, "hash_seed": payload.hash_seed,
        "minimum_count": payload.minimum_count, "minimum_increase": payload.minimum_increase,
    })
