from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.payout_transfer import PayoutTransfer
from app.models.split_run import SplitAllocation, SplitRun
from app.models.user import User
from app.models.wallet import Wallet
from app.models.wallet_funding import WalletFunding


def get_funding_receipt(
    funding_id: UUID,
    user_id: UUID,
    db: Session,
) -> dict:
    statement = (
        select(WalletFunding, User)
        .join(Wallet, WalletFunding.wallet_id == Wallet.id)
        .join(User, Wallet.user_id == User.id)
        .where(
            WalletFunding.id == funding_id,
            Wallet.user_id == user_id,
        )
    )

    result = db.execute(statement).first()

    if result is None:
        raise ValueError("Funding transaction not found")

    funding, user = result

    if funding.status != "PAID" or funding.paid_at is None:
        raise ValueError("Receipt is only available for successful funding")

    return {
        "transaction_id": funding.id,
        "transaction_type": "FUNDING",
        "receipt_number": f"FUND-{funding.payment_reference}",
        "customer_name": user.full_name,
        "customer_email": user.email,
        "amount_kobo": funding.amount_kobo,
        "currency": funding.currency,
        "status": "PAID",
        "reference": funding.payment_reference,
        "transaction_reference": funding.transaction_reference,
        "description": "Wallet funding",
        "issued_at": datetime.now(UTC),
        "completed_at": funding.paid_at,
    }


def get_payout_receipt(
    transfer_id: UUID,
    user_id: UUID,
    db: Session,
) -> dict:
    statement = (
        select(PayoutTransfer, SplitAllocation, User)
        .join(
            SplitAllocation,
            PayoutTransfer.allocation_id == SplitAllocation.id,
        )
        .join(
            SplitRun,
            SplitAllocation.split_run_id == SplitRun.id,
        )
        .join(Wallet, SplitRun.wallet_id == Wallet.id)
        .join(User, Wallet.user_id == User.id)
        .where(
            PayoutTransfer.id == transfer_id,
            Wallet.user_id == user_id,
        )
    )

    result = db.execute(statement).first()

    if result is None:
        raise ValueError("Payout transaction not found")

    transfer, allocation, user = result

    if transfer.status != "SUCCESS" or transfer.completed_at is None:
        raise ValueError("Receipt is only available for successful payouts")

    account_number = allocation.account_number

    return {
        "transaction_id": transfer.id,
        "transaction_type": "PAYOUT",
        "receipt_number": f"PAYOUT-{transfer.provider_reference}",
        "customer_name": user.full_name,
        "customer_email": user.email,
        "amount_kobo": transfer.amount_kobo,
        "currency": "NGN",
        "status": "SUCCESS",
        "reference": transfer.provider_reference,
        "transaction_reference": transfer.provider_transaction_reference,
        "description": "Beneficiary payout",
        "recipient_name": allocation.account_name,
        "recipient_bank": allocation.bank_name,
        "recipient_account_masked": (f"******{account_number[-4:]}"),
        "issued_at": datetime.now(UTC),
        "completed_at": transfer.completed_at,
    }
