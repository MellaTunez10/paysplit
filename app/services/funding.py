from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.user import User
from app.models.wallet import Wallet
from app.models.wallet_funding import WalletFunding
from app.providers.monnify import (
    MonnifyAPIError,
    MonnifyTimeoutError,
    MonnifyUnavailableError,
    monnify,
)
from app.services.ledger import post_entry
from app.services.ledger_accounts import get_or_create_monnify_clearing_account
from app.services.wallet import create_wallet


def create_funding(
    user_id: UUID,
    amount_kobo: int,
    db: Session,
) -> dict:
    if (
        isinstance(amount_kobo, bool)
        or not isinstance(amount_kobo, int)
        or amount_kobo <= 0
    ):
        raise ValueError("Amount must be a positive integer in kobo")

    user = db.scalar(select(User).where(User.id == user_id))

    if user is None or not user.is_active:
        raise ValueError("Active customer account not found")

    wallet = create_wallet(user_id, db)

    if wallet.status != "ACTIVE":
        raise ValueError("Wallet is not active")

    if wallet.currency != "NGN":
        raise ValueError("Wallet currency is not supported")

    if not settings.FRONTEND_URL.strip():
        raise MonnifyUnavailableError(
            "Wallet funding requires a configured frontend redirect URL."
        )

    payment_reference = f"PSF-{uuid4().hex.upper()}"

    funding = WalletFunding(
        wallet_id=wallet.id,
        payment_reference=payment_reference,
        amount_kobo=amount_kobo,
        currency="NGN",
        status="PENDING",
    )

    try:
        db.add(funding)
        db.commit()
        db.refresh(funding)
    except Exception:
        db.rollback()
        raise

    try:
        transaction = monnify.initialize_transaction(
            amount_kobo=amount_kobo,
            customer_name=user.full_name,
            customer_email=user.email,
            payment_reference=payment_reference,
        )

    except MonnifyAPIError:
        funding.status = "FAILED"
        db.commit()
        raise

    except (MonnifyTimeoutError, MonnifyUnavailableError):
        # Keep PENDING: Monnify may have received the request.
        raise

    if transaction["paymentReference"] != payment_reference:
        # Keep PENDING so this transaction can be investigated.
        raise ValueError("Monnify returned a mismatched payment reference")

    funding.transaction_reference = transaction["transactionReference"]

    try:
        db.commit()
        db.refresh(funding)
    except Exception:
        db.rollback()
        raise

    return {
        "payment_reference": funding.payment_reference,
        "checkout_url": transaction["checkoutUrl"],
        "amount_kobo": funding.amount_kobo,
        "currency": funding.currency,
        "status": funding.status,
    }


def verify_funding(
    user_id: UUID,
    payment_reference: str,
    db: Session,
) -> WalletFunding:
    # First, read the funding record without acquiring row locks.
    funding = db.scalar(
        select(WalletFunding).where(
            WalletFunding.payment_reference == payment_reference
        )
    )

    if funding is None:
        raise ValueError("Funding record not found")

    wallet = db.scalar(select(Wallet).where(Wallet.id == funding.wallet_id))

    if wallet is None or wallet.user_id != user_id:
        raise ValueError("Funding record not found")

    if funding.status == "PAID":
        return funding

    if funding.status != "PENDING":
        raise ValueError("Funding is not pending")

    if wallet.status != "ACTIVE":
        raise ValueError("Wallet is not active")

    # Capture the values needed for provider verification.
    funding_id = funding.id
    expected_amount_kobo = funding.amount_kobo
    expected_currency = funding.currency
    existing_transaction_reference = funding.transaction_reference

    # End the read transaction before making the external HTTP request.
    db.rollback()

    # Verify payment directly with Monnify.
    transaction = monnify.verify_transaction(payment_reference)

    if transaction["paymentReference"] != payment_reference:
        raise ValueError("Monnify returned a mismatched payment reference")

    if transaction["paymentStatus"] != "PAID":
        raise ValueError("Payment has not been completed")

    if transaction.get("currency") != expected_currency:
        raise ValueError("Payment currency does not match funding currency")

    try:
        amount_paid = Decimal(str(transaction["amountPaid"]))
        expected_amount = Decimal(expected_amount_kobo) / Decimal(100)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("Monnify returned an invalid payment amount") from exc

    if not amount_paid.is_finite() or amount_paid != expected_amount:
        raise ValueError("Payment amount does not match funding amount")

    transaction_reference = transaction["transactionReference"]

    if (
        existing_transaction_reference is not None
        and existing_transaction_reference != transaction_reference
    ):
        raise ValueError("Monnify returned a mismatched transaction reference")

    try:
        # Start a short transaction and lock the funding record.
        locked_funding = db.scalar(
            select(WalletFunding)
            .where(WalletFunding.id == funding_id)
            .with_for_update()
        )

        if locked_funding is None:
            raise ValueError("Funding record not found")

        if locked_funding.status == "PAID":
            db.rollback()
            return locked_funding

        if locked_funding.status != "PENDING":
            raise ValueError("Funding is not pending")

        # Lock and revalidate the wallet.
        locked_wallet = db.scalar(
            select(Wallet)
            .where(Wallet.id == locked_funding.wallet_id)
            .with_for_update()
        )

        if locked_wallet is None or locked_wallet.user_id != user_id:
            raise ValueError("Funding record not found")

        if locked_wallet.status != "ACTIVE":
            raise ValueError("Wallet is not active")

        if locked_wallet.currency != expected_currency:
            raise ValueError("Wallet currency does not match funding currency")

        if (
            locked_funding.amount_kobo != expected_amount_kobo
            or locked_funding.currency != expected_currency
        ):
            raise ValueError("Funding details changed during verification")

        if (
            locked_funding.transaction_reference is not None
            and locked_funding.transaction_reference != transaction_reference
        ):
            raise ValueError("Monnify returned a mismatched transaction reference")

        clearing_account = get_or_create_monnify_clearing_account(db)

        post_entry(
            db=db,
            reference=f"WALLET_FUNDING:{payment_reference}",
            description=f"Wallet funding via Monnify: {payment_reference}",
            postings=[
                {
                    "account_id": clearing_account.id,
                    "entry_type": "DEBIT",
                    "amount_kobo": locked_funding.amount_kobo,
                },
                {
                    "account_id": locked_wallet.ledger_account_id,
                    "entry_type": "CREDIT",
                    "amount_kobo": locked_funding.amount_kobo,
                },
            ],
            commit=False,
        )

        locked_funding.status = "PAID"
        locked_funding.transaction_reference = transaction_reference
        locked_funding.paid_at = datetime.now(UTC)

        # Ledger entry and funding status are committed atomically.
        db.commit()
        db.refresh(locked_funding)

        return locked_funding

    except Exception:
        db.rollback()
        raise


def process_funding_webhook(
    payment_reference: str,
    db: Session,
) -> WalletFunding:
    if not payment_reference:
        raise ValueError("Payment reference is required")

    user_id = db.scalar(
        select(Wallet.user_id)
        .join(
            WalletFunding,
            WalletFunding.wallet_id == Wallet.id,
        )
        .where(WalletFunding.payment_reference == payment_reference)
    )

    if user_id is None:
        raise ValueError("Funding record not found")

    return verify_funding(
        user_id=user_id,
        payment_reference=payment_reference,
        db=db,
    )
