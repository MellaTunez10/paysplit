from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SplitRuleCreate(BaseModel):
    beneficiary_id: UUID
    method: Literal["fixed", "percentage"]
    value: int = Field(gt=0)
    priority: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def validate_value(self):
        if self.method == "percentage" and self.value > 10_000:
            raise ValueError("Percentage value cannot exceed 10000 basis points")

        return self


class SplitRuleUpdate(BaseModel):
    beneficiary_id: UUID | None = None
    method: Literal["fixed", "percentage"] | None = None
    value: int | None = Field(default=None, gt=0)
    priority: int | None = Field(default=None, ge=0)
    is_active: bool | None = None

    @model_validator(mode="after")
    def validate_updated_rule(self):
        if self.method == "percentage" and self.value is not None:
            if self.value > 10_000:
                raise ValueError("Percentage value cannot exceed 10000 basis points")

        return self


class SplitRuleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    beneficiary_id: UUID
    method: str
    value: int
    priority: int
    is_active: bool
    created_at: datetime
    updated_at: datetime
