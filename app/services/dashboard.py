from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.payout_transfer import PayoutTransfer
from app.models.split_run import SplitAllocation, SplitRun
from app.models.wallet import Wallet
from app.models.wallet_funding import WalletFunding
from app.services.ledger import get_account_balance
from app.services.payout import ACTIVE_TRANSFER_STATUSES

FAILED_TRANSFER_STATUSES = {"FAILED", "EXPIRED"}


def get_dashboard(db: Session, user_id: UUID) -> dict:
    wallet = db.scalar(select(Wallet).where(Wallet.user_id == user_id))

    if wallet is None:
        raise ValueError("Wallet not found")

    total_funded = db.scalar(
        select(func.coalesce(func.sum(WalletFunding.amount_kobo), 0)).where(
            WalletFunding.wallet_id == wallet.id,
            WalletFunding.status == "PAID",
        )
    )

    total_allocated = db.scalar(
        select(func.coalesce(func.sum(SplitAllocation.allocated_kobo), 0))
        .join(SplitRun, SplitAllocation.split_run_id == SplitRun.id)
        .where(SplitRun.wallet_id == wallet.id)
    )

    total_paid_out = db.scalar(
        select(func.coalesce(func.sum(PayoutTransfer.amount_kobo), 0))
        .select_from(PayoutTransfer)
        .join(
            SplitAllocation,
            PayoutTransfer.allocation_id == SplitAllocation.id,
        )
        .join(
            SplitRun,
            SplitAllocation.split_run_id == SplitRun.id,
        )
        .where(
            SplitRun.wallet_id == wallet.id,
            PayoutTransfer.status == "SUCCESS",
        )
    )

    pending_count = db.scalar(
        select(func.count())
        .select_from(PayoutTransfer)
        .join(
            SplitAllocation,
            PayoutTransfer.allocation_id == SplitAllocation.id,
        )
        .join(
            SplitRun,
            SplitAllocation.split_run_id == SplitRun.id,
        )
        .where(
            SplitRun.wallet_id == wallet.id,
            PayoutTransfer.status.in_(ACTIVE_TRANSFER_STATUSES),
        )
    )

    failed_count = db.scalar(
        select(func.count())
        .select_from(PayoutTransfer)
        .join(
            SplitAllocation,
            PayoutTransfer.allocation_id == SplitAllocation.id,
        )
        .join(
            SplitRun,
            SplitAllocation.split_run_id == SplitRun.id,
        )
        .where(
            SplitRun.wallet_id == wallet.id,
            PayoutTransfer.status.in_(FAILED_TRANSFER_STATUSES),
        )
    )

    successful_count = db.scalar(
        select(func.count())
        .select_from(PayoutTransfer)
        .join(
            SplitAllocation,
            PayoutTransfer.allocation_id == SplitAllocation.id,
        )
        .join(
            SplitRun,
            SplitAllocation.split_run_id == SplitRun.id,
        )
        .where(
            SplitRun.wallet_id == wallet.id,
            PayoutTransfer.status == "SUCCESS",
        )
    )

    return {
        "wallet_id": wallet.id,
        "currency": wallet.currency,
        "wallet_status": wallet.status,
        "balance_kobo": get_account_balance(db, wallet.ledger_account_id),
        "total_funded_kobo": int(total_funded or 0),
        "total_allocated_kobo": int(total_allocated or 0),
        "total_paid_out_kobo": int(total_paid_out or 0),
        "pending_payouts_count": int(pending_count or 0),
        "failed_payouts_count": int(failed_count or 0),
        "successful_payouts_count": int(successful_count or 0),
    }
