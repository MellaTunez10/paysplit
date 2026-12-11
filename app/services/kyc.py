from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.kyc import KYCVerification
from app.models.user import User
from app.providers.dojah import (
    DojahAPIError,
    DojahTimeoutError,
    DojahUnavailableError,
    dojah,
)

BVN_NAME_MATCH_FIELDS = (
    "first_name",
    "last_name",
)

BVN_OTHER_MATCH_FIELDS = (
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
        require_name_match = (
            settings.APP_ENV.lower() == "production"
            or settings.DOJAH_REQUIRE_NAME_MATCH
        )

        identity_passed = all(
            entity.get(field, {}).get("status") is True
            for field in BVN_OTHER_MATCH_FIELDS
        )

        if require_name_match:
            identity_passed = identity_passed and all(
                entity.get(field, {}).get("status") is True
                for field in BVN_NAME_MATCH_FIELDS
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


def create_kyc_session(
    user_id: UUID,
    method: str,
    db: Session,
) -> dict[str, str]:
    verification = (
        db.query(KYCVerification).filter(KYCVerification.user_id == user_id).first()
    )

    if verification is not None and verification.status == "verified":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="KYC verification is already complete.",
        )

    user = db.query(User).filter(User.id == user_id).first()

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )
    if not settings.DOJAH_WIDGET_ID.strip():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Dojah widget verification is not configured.",
        )

    reference_id = uuid4().hex

    if verification is None:
        verification = KYCVerification(
            user_id=user_id,
            method=method,
            status="pending",
            provider_ref=reference_id,
        )
        db.add(verification)
    else:
        verification.method = method
        verification.status = "pending"
        verification.provider_ref = reference_id

    try:
        db.commit()
    except Exception:
        db.rollback()
        raise

    return {
        "widget_id": settings.DOJAH_WIDGET_ID,
        "reference_id": reference_id,
    }


def process_kyc_webhook(
    payload: dict[str, Any],
    db: Session,
) -> dict[str, str]:
    reference_id = payload.get("reference_id")

    if not isinstance(reference_id, str) or not reference_id.strip():
        raise ValueError("Missing KYC reference")

    verification = (
        db.query(KYCVerification)
        .filter(KYCVerification.provider_ref == reference_id)
        .first()
    )

    if verification is None:
        return {"status": "ignored"}

    if verification.status == "verified":
        return {"status": "already_verified"}

    if verification.status == "failed":
        return {"status": "already_failed"}

    event_status = payload.get("verification_status")

    if event_status in ("Ongoing", "Pending"):
        return {"status": "pending"}

    if event_status not in ("Completed", "Failed", "Abandoned"):
        return {"status": "ignored"}

    if event_status in ("Failed", "Abandoned"):
        verification.status = "failed"
    else:
        data = payload.get("data")

        data_is_valid = (
            isinstance(data, dict)
            and bool(data)
            and all(isinstance(step, dict) for step in data.values())
        )

        checked_steps = (
            [step for step in data.values() if "status" in step]
            if data_is_valid
            else []
        )

        steps_passed = bool(checked_steps) and all(
            step["status"] is True for step in checked_steps
        )

        aml = payload.get("aml")
        aml_passed = aml is None or (
            isinstance(aml, dict) and aml.get("status") is True
        )

        verification.status = (
            "verified"
            if payload.get("status") is True and steps_passed and aml_passed
            else "failed"
        )

    try:
        db.commit()
    except Exception:
        db.rollback()
        raise

    return {"status": verification.status}
