from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class BatchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    label: str = Field(min_length=1, max_length=100)
    data: dict


class RunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input_id: UUID
    minimum_count: int | None = Field(default=None, ge=1, le=1_536_000)
    minimum_increase: int | None = Field(default=None, ge=1, le=1_536_000)
