from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models.kyc import KYCVerification
from app.providers.dojah import (
    DojahAPIError,
    DojahTimeoutError,
    DojahUnavailableError,
    dojah,
)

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
    verification = (
        db.query(KYCVerification).filter(KYCVerification.user_id == user_id).first()
    )

    if verification is not None and verification.status == "verified":
        return verification

    try:
        result = dojah.verify_identity(method, number)

    except DojahTimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Identity verification provider timed out.",
        ) from exc

    except DojahUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Identity verification service is temporarily unavailable.",
        ) from exc

    except DojahAPIError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Identity verification provider returned an invalid response.",
        ) from exc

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

    if verification is None:
        verification = KYCVerification(user_id=user_id)
        db.add(verification)

    verification.method = method
    verification.status = "pending" if identity_passed else "failed"
    verification.id_last4 = number[-4:]

    db.commit()
    db.refresh(verification)

    return verification
