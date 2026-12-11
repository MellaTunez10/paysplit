from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class DashboardResponse(BaseModel):
    wallet_id: UUID
    currency: Literal["NGN"]
    wallet_status: Literal["ACTIVE", "FROZEN", "CLOSED"]

    balance_kobo: int

    total_funded_kobo: int
    total_allocated_kobo: int
    total_paid_out_kobo: int

    pending_payouts_count: int
    failed_payouts_count: int
    successful_payouts_count: int
