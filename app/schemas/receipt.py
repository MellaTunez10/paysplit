from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class ReceiptResponse(BaseModel):
    transaction_id: UUID
    transaction_type: Literal["FUNDING", "PAYOUT"]
    receipt_number: str
    customer_name: str
    customer_email: str
    amount_kobo: int
    currency: Literal["NGN"]
    status: Literal["PAID", "SUCCESS"]
    reference: str
    transaction_reference: str | None = None
    description: str
    recipient_name: str | None = None
    recipient_bank: str | None = None
    recipient_account_masked: str | None = None
    issued_at: datetime
    completed_at: datetime
