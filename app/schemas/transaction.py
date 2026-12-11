from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class TransactionItem(BaseModel):
    id: UUID
    type: Literal["FUNDING", "PAYOUT"]
    reference: str
    amount_kobo: int
    currency: Literal["NGN"]
    status: str
    created_at: datetime


class TransactionHistoryResponse(BaseModel):
    items: list[TransactionItem]
    total: int
    limit: int
    offset: int
