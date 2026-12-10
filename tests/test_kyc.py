from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.providers.dojah import (
    DojahAPIError,
    DojahTimeoutError,
    DojahUnavailableError,
)
from app.schemas.kyc import KYCIdentityRequest
from app.services.kyc import verify_identity


def make_db():
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None
    return db


@patch("app.services.kyc.dojah.verify_identity")
def test_bvn_verification_passes(mock_dojah):
    mock_dojah.return_value = {
        "entity": {
            "first_name": {"status": True},
            "last_name": {"status": True},
            "date_of_birth": {"status": True},
            "phone_number": {"status": True},
        }
    }

    db = make_db()
    verification = verify_identity(uuid4(), "bvn", "22222222222", db)

    assert verification.status == "pending"
    assert verification.method == "bvn"
    assert verification.id_last4 == "2222"


@patch("app.services.kyc.dojah.verify_identity")
def test_bvn_verification_fails_if_one_match_fails(mock_dojah):
    mock_dojah.return_value = {
        "entity": {
            "first_name": {"status": True},
            "last_name": {"status": False},
            "date_of_birth": {"status": True},
            "phone_number": {"status": True},
        }
    }

    db = make_db()
    verification = verify_identity(uuid4(), "bvn", "22222222222", db)

    assert verification.status == "failed"


@patch("app.services.kyc.dojah.verify_identity")
def test_nin_lookup_with_required_fields_passes(mock_dojah):
    mock_dojah.return_value = {
        "entity": {
            "first_name": "Test",
            "last_name": "User",
            "date_of_birth": "1990-01-01",
        }
    }

    db = make_db()
    verification = verify_identity(uuid4(), "nin", "70123456789", db)

    assert verification.status == "pending"
    assert verification.method == "nin"


@patch("app.services.kyc.dojah.verify_identity")
def test_nin_lookup_fails_if_required_field_is_missing(mock_dojah):
    mock_dojah.return_value = {
        "entity": {
            "first_name": "Test",
            "last_name": "User",
        }
    }

    db = make_db()
    verification = verify_identity(uuid4(), "nin", "70123456789", db)

    assert verification.status == "failed"


@pytest.mark.parametrize(
    ("provider_error", "expected_status"),
    [
        (DojahTimeoutError, 504),
        (DojahUnavailableError, 503),
        (DojahAPIError, 502),
    ],
)
@patch("app.services.kyc.dojah.verify_identity")
def test_provider_errors_are_mapped_to_http_errors(
    mock_dojah,
    provider_error,
    expected_status,
):
    mock_dojah.side_effect = provider_error("Provider failure")

    db = make_db()

    with pytest.raises(HTTPException) as exc_info:
        verify_identity(uuid4(), "bvn", "22222222222", db)

    assert exc_info.value.status_code == expected_status
    db.commit.assert_not_called()


@patch("app.services.kyc.dojah.verify_identity")
def test_verified_user_is_not_downgraded(mock_dojah):
    user_id = uuid4()
    existing = MagicMock()
    existing.status = "verified"
    existing.method = "bvn"
    existing.id_last4 = "2222"

    db = make_db()
    db.query.return_value.filter.return_value.first.return_value = existing

    verification = verify_identity(
        user_id,
        "bvn",
        "33333333333",
        db,
    )

    assert verification.status == "verified"
    assert verification.id_last4 == "2222"
    mock_dojah.assert_not_called()
    db.commit.assert_not_called()


@patch("app.services.kyc.dojah.verify_identity")
def test_failed_user_can_retry_verification(mock_dojah):
    user_id = uuid4()
    existing = MagicMock()
    existing.status = "failed"

    mock_dojah.return_value = {
        "entity": {
            "first_name": {"status": True},
            "last_name": {"status": True},
            "date_of_birth": {"status": True},
            "phone_number": {"status": True},
        }
    }

    db = make_db()
    db.query.return_value.filter.return_value.first.return_value = existing

    verification = verify_identity(
        user_id,
        "bvn",
        "22222222222",
        db,
    )

    assert verification.status == "pending"
    assert verification.id_last4 == "2222"
    mock_dojah.assert_called_once()
    db.commit.assert_called_once()


@patch("app.services.kyc.dojah.verify_identity")
def test_pending_user_can_retry_verification(mock_dojah):
    user_id = uuid4()
    existing = MagicMock()
    existing.status = "pending"

    mock_dojah.return_value = {
        "entity": {
            "first_name": {"status": True},
            "last_name": {"status": False},
            "date_of_birth": {"status": True},
            "phone_number": {"status": True},
        }
    }

    db = make_db()
    db.query.return_value.filter.return_value.first.return_value = existing

    verification = verify_identity(
        user_id,
        "bvn",
        "22222222222",
        db,
    )

    assert verification.status == "failed"
    mock_dojah.assert_called_once()
    db.commit.assert_called_once()


@pytest.mark.parametrize(
    "number",
    [
        "1234567890",
        "123456789012",
        "1234567890a",
        "12345 78901",
        "12345-78901",
        "abcdefghijk",
    ],
)
def test_kyc_identity_request_rejects_invalid_numbers(number):
    with pytest.raises(ValidationError):
        KYCIdentityRequest(method="bvn", number=number)


@pytest.mark.parametrize("method", ["bvn", "nin"])
def test_kyc_identity_request_accepts_valid_numbers(method):
    request = KYCIdentityRequest(
        method=method,
        number="22222222222",
    )

    assert request.method == method
    assert request.number == "22222222222"
