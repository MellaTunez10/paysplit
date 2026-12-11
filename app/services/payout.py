from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from uuid import UUID, uuid4

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.payout_transfer import PayoutTransfer
from app.models.split_run import SplitAllocation, SplitRun
from app.providers.monnify import (
    MonnifyAPIError,
    MonnifyTimeoutError,
    MonnifyUnavailableError,
    monnify,
)
from app.services.ledger import post_entry
from app.services.ledger_accounts import (
    get_or_create_beneficiary_payouts_account,
    get_or_create_monnify_clearing_account,
)

ACTIVE_TRANSFER_STATUSES = {
    "PENDING",
    "SUBMITTING",
    "AWAITING_PROCESSING",
    "PENDING_AUTHORIZATION",
    "AUTHORIZING",
    "OTP_EMAIL_DISPATCH_FAILED",
    "IN_PROGRESS",
}

SUCCESSFUL_TRANSFER_STATUSES = {"SUCCESS"}

ALLOWED_TRANSFER_STATUSES = ACTIVE_TRANSFER_STATUSES | {
    "SUCCESS",
    "FAILED",
    "REVERSED",
    "EXPIRED",
}


def normalize_transfer_status(status: str) -> str:
    if not isinstance(status, str):
        raise ValueError("Monnify returned an invalid transfer status")

    normalized = status.strip().upper()

    if normalized == "COMPLETED":
        normalized = "SUCCESS"

    if normalized not in ALLOWED_TRANSFER_STATUSES:
        raise ValueError(f"Unsupported Monnify transfer status: {status}")

    return normalized


def create_transfer_attempt(
    allocation_id: UUID,
    db: Session,
) -> PayoutTransfer:
    try:
        allocation = db.scalar(
            select(SplitAllocation)
            .where(SplitAllocation.id == allocation_id)
            .with_for_update()
        )

        if allocation is None:
            raise ValueError("Split allocation not found")

        if allocation.allocated_kobo <= 0:
            raise ValueError("Allocation has no funds to transfer")

        existing = db.scalar(
            select(PayoutTransfer)
            .where(
                PayoutTransfer.allocation_id == allocation.id,
                PayoutTransfer.status.in_(
                    ACTIVE_TRANSFER_STATUSES | SUCCESSFUL_TRANSFER_STATUSES
                ),
            )
            .order_by(PayoutTransfer.attempt_number.desc())
        )

        if existing is not None:
            raise ValueError("Allocation already has an active or successful transfer")

        latest_attempt = db.scalar(
            select(func.max(PayoutTransfer.attempt_number)).where(
                PayoutTransfer.allocation_id == allocation.id
            )
        )

        transfer = PayoutTransfer(
            allocation_id=allocation.id,
            attempt_number=(latest_attempt or 0) + 1,
            provider_reference=f"PSP-{uuid4().hex.upper()}",
            amount_kobo=allocation.allocated_kobo,
            status="PENDING",
        )

        db.add(transfer)
        db.commit()
        db.refresh(transfer)

        return transfer

    except Exception:
        db.rollback()
        raise


def submit_transfer(
    transfer_id: UUID,
    db: Session,
) -> PayoutTransfer:
    try:
        transfer = db.scalar(
            select(PayoutTransfer)
            .where(PayoutTransfer.id == transfer_id)
            .with_for_update()
        )

        if transfer is None:
            raise ValueError("Payout transfer not found")

        if transfer.status != "PENDING":
            raise ValueError("Only PENDING transfers can be submitted")

        allocation = db.get(SplitAllocation, transfer.allocation_id)

        if allocation is None:
            raise ValueError("Split allocation not found")

        amount_kobo = transfer.amount_kobo
        reference = transfer.provider_reference
        account_number = allocation.account_number
        account_name = allocation.account_name
        bank_code = allocation.bank_code

        # Claim the transfer before making the external request.
        transfer.status = "SUBMITTING"
        db.commit()

    except Exception:
        db.rollback()
        raise

    response = monnify.initiate_transfer(
        amount_kobo=amount_kobo,
        reference=reference,
        narration=f"PaySplit beneficiary payout {reference}",
        destination_account_number=account_number,
        destination_account_name=account_name,
        destination_bank_code=bank_code,
    )

    status = normalize_transfer_status(response.get("status"))

    transaction_reference = response.get("transactionReference")
    if transaction_reference is not None and not isinstance(transaction_reference, str):
        raise ValueError("Monnify returned an invalid transaction reference")

    try:
        locked_transfer = db.scalar(
            select(PayoutTransfer)
            .where(PayoutTransfer.id == transfer_id)
            .with_for_update()
        )

        if locked_transfer is None:
            raise ValueError("Payout transfer not found")

        if locked_transfer.status != "SUBMITTING":
            raise ValueError("Payout transfer status changed during submission")

        locked_transfer.status = status

        if transaction_reference:
            locked_transfer.provider_transaction_reference = transaction_reference

        db.commit()
        db.refresh(locked_transfer)

        return locked_transfer

    except Exception:
        db.rollback()
        raise


def apply_transfer_status(
    transfer_id: UUID,
    provider_status: str,
    db: Session,
    transaction_reference: str | None = None,
) -> PayoutTransfer:
    status = normalize_transfer_status(provider_status)

    try:
        transfer = db.scalar(
            select(PayoutTransfer)
            .where(PayoutTransfer.id == transfer_id)
            .with_for_update()
        )

        if transfer is None:
            raise ValueError("Payout transfer not found")

        current_status = transfer.status

        # Duplicate status notifications must not create duplicate journals.
        if current_status == status:
            return transfer

        if current_status == "SUCCESS" and status == "REVERSED":
            pending_account = get_or_create_beneficiary_payouts_account(db)
            clearing_account = get_or_create_monnify_clearing_account(db)

            post_entry(
                db,
                reference=f"PAYOUT_REVERSED:{transfer.provider_reference}",
                description="Beneficiary payout reversal",
                postings=[
                    {
                        "account_id": clearing_account.id,
                        "entry_type": "DEBIT",
                        "amount_kobo": transfer.amount_kobo,
                    },
                    {
                        "account_id": pending_account.id,
                        "entry_type": "CREDIT",
                        "amount_kobo": transfer.amount_kobo,
                    },
                ],
                commit=False,
            )

        elif status == "SUCCESS":
            if current_status not in ACTIVE_TRANSFER_STATUSES:
                raise ValueError(
                    f"Cannot mark transfer successful from {current_status}"
                )

            pending_account = get_or_create_beneficiary_payouts_account(db)
            clearing_account = get_or_create_monnify_clearing_account(db)

            post_entry(
                db,
                reference=f"PAYOUT_SETTLED:{transfer.provider_reference}",
                description="Successful beneficiary payout",
                postings=[
                    {
                        "account_id": pending_account.id,
                        "entry_type": "DEBIT",
                        "amount_kobo": transfer.amount_kobo,
                    },
                    {
                        "account_id": clearing_account.id,
                        "entry_type": "CREDIT",
                        "amount_kobo": transfer.amount_kobo,
                    },
                ],
                commit=False,
            )

        elif status == "REVERSED":
            raise ValueError("Only a successful transfer can be reversed")

        elif status in {"FAILED", "EXPIRED"}:
            if current_status not in ACTIVE_TRANSFER_STATUSES:
                raise ValueError(
                    f"Cannot mark transfer {status.lower()} from {current_status}"
                )

        elif status in ACTIVE_TRANSFER_STATUSES:
            if current_status not in ACTIVE_TRANSFER_STATUSES:
                raise ValueError(
                    f"Cannot change transfer from {current_status} to {status}"
                )

        transfer.status = status

        if transaction_reference:
            transfer.provider_transaction_reference = transaction_reference

        if status in {"SUCCESS", "FAILED", "EXPIRED", "REVERSED"}:
            transfer.completed_at = datetime.now(UTC)

        db.commit()
        db.refresh(transfer)

        return transfer

    except Exception:
        db.rollback()
        raise


def authorize_payout_transfer(
    transfer_id: UUID,
    authorization_code: str,
    db: Session,
) -> PayoutTransfer:
    transfer = db.get(PayoutTransfer, transfer_id)

    if transfer is None:
        raise ValueError("Payout transfer not found")

    reference = transfer.provider_reference

    try:
        result = db.execute(
            update(PayoutTransfer)
            .where(
                PayoutTransfer.id == transfer_id,
                PayoutTransfer.status == "PENDING_AUTHORIZATION",
            )
            .values(status="AUTHORIZING")
        )

        if result.rowcount != 1:
            db.rollback()
            raise ValueError("Transfer is not awaiting authorization")

        # Persist the claim before contacting Monnify.
        db.commit()

    except Exception:
        db.rollback()
        raise

    # Reconciliation handles uncertain provider outcomes.
    response = monnify.authorize_transfer(
        reference=reference,
        authorization_code=authorization_code,
    )

    if response.get("reference") != reference:
        raise ValueError("Monnify returned a mismatched transfer reference")

    provider_status = response.get("status")

    transaction_reference = response.get("transactionReference")
    if transaction_reference is not None and not isinstance(transaction_reference, str):
        raise ValueError("Monnify returned an invalid transaction reference")

    return apply_transfer_status(
        transfer_id=transfer_id,
        provider_status=provider_status,
        transaction_reference=transaction_reference,
        db=db,
    )


def reconcile_transfer_status(
    transfer_id: UUID,
    db: Session,
) -> PayoutTransfer:
    transfer = db.get(PayoutTransfer, transfer_id)

    if transfer is None:
        raise ValueError("Payout transfer not found")

    if transfer.status in {"SUCCESS", "FAILED", "EXPIRED", "REVERSED"}:
        return transfer

    reference = transfer.provider_reference

    # Do not hold a database transaction open during the provider request.
    db.rollback()

    response = monnify.get_transfer_status(reference)

    if response.get("reference") != reference:
        raise ValueError("Monnify returned a mismatched transfer reference")

    provider_status = response.get("status")

    transaction_reference = response.get("transactionReference")
    if transaction_reference is not None and not isinstance(transaction_reference, str):
        raise ValueError("Monnify returned an invalid transaction reference")

    return apply_transfer_status(
        transfer_id=transfer_id,
        provider_status=provider_status,
        transaction_reference=transaction_reference,
        db=db,
    )


def process_payout_webhook(
    provider_reference: str,
    amount: str | int | float,
    currency: str,
    provider_status: str,
    db: Session,
    transaction_reference: str | None = None,
) -> PayoutTransfer:
    if not isinstance(provider_reference, str) or not provider_reference.strip():
        raise ValueError("Invalid payout reference")

    if not isinstance(currency, str) or currency.strip().upper() != "NGN":
        raise ValueError("Invalid payout currency")

    try:
        webhook_amount = Decimal(str(amount))
    except (InvalidOperation, ValueError):
        raise ValueError("Invalid payout amount") from None

    if not webhook_amount.is_finite() or webhook_amount <= 0:
        raise ValueError("Invalid payout amount")

    transfer = db.scalar(
        select(PayoutTransfer).where(
            PayoutTransfer.provider_reference == provider_reference.strip()
        )
    )

    if transfer is None:
        raise ValueError("Payout transfer not found")

    expected_amount = Decimal(transfer.amount_kobo) / Decimal(100)

    if webhook_amount != expected_amount:
        raise ValueError("Payout amount does not match")

    if transaction_reference is not None and not isinstance(transaction_reference, str):
        raise ValueError("Invalid payout transaction reference")

    return apply_transfer_status(
        transfer_id=transfer.id,
        provider_status=provider_status,
        transaction_reference=transaction_reference,
        db=db,
    )


def run_now(
    split_run_id: UUID,
    db: Session,
) -> tuple[list[PayoutTransfer], int]:
    split_run = db.get(SplitRun, split_run_id)

    if split_run is None:
        raise ValueError("Split run not found")

    allocations = db.scalars(
        select(SplitAllocation)
        .where(SplitAllocation.split_run_id == split_run_id)
        .order_by(SplitAllocation.created_at, SplitAllocation.id)
    ).all()

    transfers = []
    skipped_count = 0

    for allocation in allocations:
        if allocation.allocated_kobo <= 0 or allocation.skip_reason:
            skipped_count += 1
            continue

        transfer = db.scalar(
            select(PayoutTransfer)
            .where(PayoutTransfer.allocation_id == allocation.id)
            .order_by(PayoutTransfer.attempt_number.desc())
        )

        if transfer is None:
            try:
                transfer = create_transfer_attempt(allocation.id, db)
            except ValueError:
                # Another request may have created the attempt first.
                transfer = db.scalar(
                    select(PayoutTransfer)
                    .where(PayoutTransfer.allocation_id == allocation.id)
                    .order_by(PayoutTransfer.attempt_number.desc())
                )

                if transfer is None:
                    raise

        # Only PENDING attempts have not begun provider submission.
        if transfer.status == "PENDING":
            try:
                transfer = submit_transfer(transfer.id, db)
            except (
                MonnifyAPIError,
                MonnifyTimeoutError,
                MonnifyUnavailableError,
                ValueError,
            ):
                # Keep the persisted state. Reconciliation handles
                # uncertain submissions; Run Now must not resend them.
                db.refresh(transfer)

        transfers.append(transfer)

    return transfers, skipped_count
