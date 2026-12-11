from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.beneficiary import Beneficiary
from app.models.user import User
from app.providers.monnify import monnify


def create_beneficiary(
    user_id: UUID,
    account_number: str,
    bank_code: str,
    db: Session,
) -> Beneficiary:
    user = db.scalar(select(User).where(User.id == user_id))

    if user is None or not user.is_active:
        raise ValueError("Active customer account not found")

    existing = db.scalar(
        select(Beneficiary).where(
            Beneficiary.user_id == user_id,
            Beneficiary.account_number == account_number,
            Beneficiary.bank_code == bank_code,
        )
    )

    if existing is not None:
        raise ValueError("Beneficiary already exists")

    account_details = monnify.validate_bank_account(
        account_number=account_number,
        bank_code=bank_code,
    )

    beneficiary = Beneficiary(
        user_id=user_id,
        account_number=account_details["accountNumber"],
        account_name=account_details["accountName"],
        bank_code=account_details["bankCode"],
        bank_name=account_details["bankName"],
        status="ACTIVE",
    )

    try:
        db.add(beneficiary)
        db.commit()
        db.refresh(beneficiary)

        return beneficiary

    except Exception:
        db.rollback()
        raise


def get_user_beneficiaries(
    user_id: UUID,
    db: Session,
) -> list[Beneficiary]:
    return list(
        db.scalars(
            select(Beneficiary)
            .where(Beneficiary.user_id == user_id)
            .order_by(Beneficiary.created_at.desc())
        ).all()
    )
