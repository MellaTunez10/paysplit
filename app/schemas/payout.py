from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class PayoutTransferResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    allocation_id: UUID
    attempt_number: int
    provider_reference: str
    provider_transaction_reference: str | None
    amount_kobo: int
    status: str
    failure_reason: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


class PayoutAuthorizationRequest(BaseModel):
    authorization_code: SecretStr = Field(min_length=1, max_length=32)


class RunNowResponse(BaseModel):
    split_run_id: UUID
    transfers: list[PayoutTransferResponse]
    skipped_allocations: int
