from uuid import UUID

from sqlalchemy.orm import Session

from app.models.kyc import KYCVerification
from app.providers.dojah import dojah

BVN_MATCH_FIELDS = (
    "first_name",
    "last_name",
    "date_of_birth",
    "phone_number",
)

NIN_REQUIRED_FIELDS = (
    "first_name",
    "last_name",
    "date_of_birth",
)


def verify_identity(
    user_id: UUID,
    method: str,
    number: str,
    db: Session,
) -> KYCVerification:
    result = dojah.verify_identity(method, number)
    entity = result.get("entity", {})

    if method == "bvn":
        identity_passed = all(
            entity.get(field, {}).get("status") is True for field in BVN_MATCH_FIELDS
        )
    else:
        identity_passed = all(
            isinstance(entity.get(field), str) and bool(entity[field].strip())
            for field in NIN_REQUIRED_FIELDS
        )

    verification = (
        db.query(KYCVerification).filter(KYCVerification.user_id == user_id).first()
    )

    if verification is None:
        verification = KYCVerification(user_id=user_id)
        db.add(verification)

    verification.method = method
    verification.status = "pending" if identity_passed else "failed"
    verification.id_last4 = number[-4:]

    db.commit()
    db.refresh(verification)

    return verification
