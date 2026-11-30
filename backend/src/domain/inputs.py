from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


Code = Annotated[str, Field(pattern=r"^[A-Z0-9][A-Z0-9_-]{0,23}$")]
Period = Literal["baseline", "current"]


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
