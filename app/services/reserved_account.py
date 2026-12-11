from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.kyc import KYCVerification
from app.models.reserved_account import ReservedAccount, ReservedBankAccount
from app.models.user import User
from app.providers.monnify import monnify


def create_reserved_account(
    user_id: UUID,
    identity_number: str,
    db: Session,
) -> dict:
    if len(identity_number) != 11 or not identity_number.isdigit():
        raise ValueError("BVN or NIN must contain exactly 11 digits")

    existing = db.scalar(
        select(ReservedAccount).where(ReservedAccount.user_id == user_id)
    )

    if existing is not None:
        raise ValueError("Reserved account already exists")

    verification = db.scalar(
        select(KYCVerification).where(KYCVerification.user_id == user_id)
    )

    if verification is None or verification.status != "verified":
        raise ValueError("Complete KYC verification before creating a reserved account")

    if verification.method not in ("bvn", "nin"):
        raise ValueError("Verified KYC method is invalid")

    if verification.id_last4 != identity_number[-4:]:
        raise ValueError("Identity number does not match verified KYC")

    user = db.scalar(select(User).where(User.id == user_id))

    if user is None or not user.is_active:
        raise ValueError("Active customer account not found")

    account_reference = f"PS-{user_id.hex.upper()}"

    response = monnify.create_reserved_account(
        account_reference=account_reference,
        account_name=user.full_name,
        customer_name=user.full_name,
        customer_email=user.email,
        identity_method=verification.method,
        identity_number=identity_number,
    )

    if response["accountReference"] != account_reference:
        raise ValueError("Monnify returned a mismatched account reference")

    reserved_account = ReservedAccount(
        user_id=user_id,
        account_reference=account_reference,
        reservation_reference=response["reservationReference"],
        status=response["status"],
    )

    try:
        db.add(reserved_account)
        db.flush()

        accounts = []

        for account in response["accounts"]:
            bank_account = ReservedBankAccount(
                reserved_account_id=reserved_account.id,
                bank_code=account["bankCode"],
                bank_name=account["bankName"],
                account_number=account["accountNumber"],
                account_name=account["accountName"],
            )
            db.add(bank_account)
            accounts.append(bank_account)

        db.commit()

        return {
            "account_reference": reserved_account.account_reference,
            "reservation_reference": reserved_account.reservation_reference,
            "status": reserved_account.status,
            "accounts": [
                {
                    "bank_code": account.bank_code,
                    "bank_name": account.bank_name,
                    "account_number": account.account_number,
                    "account_name": account.account_name,
                }
                for account in accounts
            ],
        }

    except Exception:
        db.rollback()
        raise
