from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class WalletFundingRequest(BaseModel):
    amount_kobo: int = Field(
        gt=0,
        strict=True,
        description="Funding amount in kobo",
    )


class WalletFundingResponse(BaseModel):
    payment_reference: str
    checkout_url: str
    amount_kobo: int
    currency: Literal["NGN"]
    status: Literal["PENDING"]


class WalletFundingVerificationRequest(BaseModel):
    payment_reference: str = Field(min_length=1, max_length=100)


class WalletFundingVerificationResponse(BaseModel):
    payment_reference: str
    transaction_reference: str | None
    amount_kobo: int
    currency: Literal["NGN"]
    status: Literal["PAID"]
    paid_at: datetime


class WalletResponse(BaseModel):
    id: UUID
    currency: Literal["NGN"]
    status: Literal["ACTIVE", "FROZEN", "CLOSED"]
    balance_kobo: int
