from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class KYCIdentityRequest(BaseModel):
    method: Literal["bvn", "nin"]
    number: str = Field(
        min_length=11,
        max_length=11,
        pattern=r"^\d{11}$",
    )


class KYCVerificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    method: str
    status: str
    id_last4: str | None


class KYCSessionResponse(BaseModel):
    widget_id: str
    reference_id: str


class KYCSessionRequest(BaseModel):
    method: Literal["bvn", "nin"]
