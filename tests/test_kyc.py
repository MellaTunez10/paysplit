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
from app.services.kyc import (
    create_kyc_session,
    process_kyc_webhook,
    verify_identity,
)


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
def test_bvn_verification_fails_if_one_match_fails(mock_dojah, monkeypatch):
    mock_dojah.return_value = {
        "entity": {
            "first_name": {"status": True},
            "last_name": {"status": False},
            "date_of_birth": {"status": True},
            "phone_number": {"status": True},
        }
    }
    monkeypatch.setattr(
        "app.services.kyc.settings.DOJAH_REQUIRE_NAME_MATCH",
        True,
    )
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


def test_create_kyc_session_rejects_missing_widget_id(monkeypatch):
    user_id = uuid4()
    user = MagicMock()

    db = make_db()
    db.query.return_value.filter.return_value.first.side_effect = [
        None,
        user,
    ]

    monkeypatch.setattr(
        "app.services.kyc.settings.DOJAH_WIDGET_ID",
        "",
    )

    with pytest.raises(HTTPException) as exc_info:
        create_kyc_session(user_id, "bvn", db)

    assert exc_info.value.status_code == 503
    db.add.assert_not_called()
    db.commit.assert_not_called()


@patch("app.services.kyc.dojah.verify_identity")
def test_pending_user_can_retry_verification(mock_dojah, monkeypatch):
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
    monkeypatch.setattr(
        "app.services.kyc.settings.DOJAH_REQUIRE_NAME_MATCH",
        True,
    )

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


@patch("app.services.kyc.dojah.verify_identity")
def test_bvn_verification_allows_name_mismatch_in_development(
    mock_dojah,
    monkeypatch,
):
    monkeypatch.setattr(
        "app.services.kyc.settings.APP_ENV",
        "development",
    )
    monkeypatch.setattr(
        "app.services.kyc.settings.DOJAH_REQUIRE_NAME_MATCH",
        False,
    )

    mock_dojah.return_value = {
        "entity": {
            "first_name": {"status": False},
            "last_name": {"status": False},
            "date_of_birth": {"status": True},
            "phone_number": {"status": True},
        }
    }

    db = make_db()

    verification = verify_identity(
        uuid4(),
        "bvn",
        "22222222222",
        db,
    )

    assert verification.status == "pending"


@patch("app.services.kyc.dojah.verify_identity")
def test_bvn_verification_enforces_name_match_in_production(
    mock_dojah,
    monkeypatch,
):
    monkeypatch.setattr(
        "app.services.kyc.settings.APP_ENV",
        "production",
    )
    monkeypatch.setattr(
        "app.services.kyc.settings.DOJAH_REQUIRE_NAME_MATCH",
        False,
    )

    mock_dojah.return_value = {
        "entity": {
            "first_name": {"status": False},
            "last_name": {"status": True},
            "date_of_birth": {"status": True},
            "phone_number": {"status": True},
        }
    }

    db = make_db()

    verification = verify_identity(
        uuid4(),
        "bvn",
        "22222222222",
        db,
    )

    assert verification.status == "failed"


def test_create_kyc_session_creates_new_verification(monkeypatch):
    user_id = uuid4()
    user = MagicMock()

    db = make_db()
    db.query.return_value.filter.return_value.first.side_effect = [
        None,
        user,
    ]

    monkeypatch.setattr(
        "app.services.kyc.settings.DOJAH_WIDGET_ID",
        "test-widget-id",
    )

    result = create_kyc_session(user_id, "bvn", db)

    verification = db.add.call_args.args[0]

    assert verification.user_id == user_id
    assert verification.method == "bvn"
    assert verification.status == "pending"
    assert verification.provider_ref == result["reference_id"]
    assert result["widget_id"] == "test-widget-id"
    assert len(result["reference_id"]) == 32
    db.commit.assert_called_once()


def test_create_kyc_session_reuses_pending_verification():
    user_id = uuid4()
    existing = MagicMock()
    existing.status = "pending"
    user = MagicMock()

    db = make_db()
    db.query.return_value.filter.return_value.first.side_effect = [
        existing,
        user,
    ]

    result = create_kyc_session(user_id, "nin", db)

    assert existing.method == "nin"
    assert existing.status == "pending"
    assert existing.provider_ref == result["reference_id"]
    db.add.assert_not_called()
    db.commit.assert_called_once()


def test_create_kyc_session_rejects_verified_user():
    user_id = uuid4()
    existing = MagicMock()
    existing.status = "verified"

    db = make_db()
    db.query.return_value.filter.return_value.first.return_value = existing

    with pytest.raises(HTTPException) as exc_info:
        create_kyc_session(user_id, "bvn", db)

    assert exc_info.value.status_code == 409
    db.commit.assert_not_called()


def test_create_kyc_session_rolls_back_on_commit_failure():
    user_id = uuid4()
    user = MagicMock()

    db = make_db()
    db.query.return_value.filter.return_value.first.side_effect = [
        None,
        user,
    ]
    db.commit.side_effect = RuntimeError("Database failure")

    with pytest.raises(RuntimeError, match="Database failure"):
        create_kyc_session(user_id, "bvn", db)

    db.rollback.assert_called_once()


def test_kyc_webhook_ignores_unknown_reference():
    db = make_db()

    result = process_kyc_webhook(
        {
            "reference_id": "unknown-reference",
            "verification_status": "Completed",
        },
        db,
    )

    assert result == {"status": "ignored"}
    db.commit.assert_not_called()


def test_kyc_webhook_rejects_missing_reference():
    db = make_db()

    with pytest.raises(ValueError, match="Missing KYC reference"):
        process_kyc_webhook(
            {"verification_status": "Completed"},
            db,
        )

    db.query.assert_not_called()


def test_kyc_webhook_keeps_ongoing_verification_pending():
    existing = MagicMock()
    existing.status = "pending"

    db = make_db()
    db.query.return_value.filter.return_value.first.return_value = existing

    result = process_kyc_webhook(
        {
            "reference_id": "test-reference",
            "verification_status": "Ongoing",
        },
        db,
    )

    assert result == {"status": "pending"}
    db.commit.assert_not_called()


def test_kyc_webhook_marks_successful_verification_verified():
    existing = MagicMock()
    existing.status = "pending"

    db = make_db()
    db.query.return_value.filter.return_value.first.return_value = existing

    result = process_kyc_webhook(
        {
            "reference_id": "test-reference",
            "verification_status": "Completed",
            "status": True,
            "data": {
                "identity": {"status": True},
                "selfie": {"status": True},
                "aml": {"status": True},
            },
        },
        db,
    )

    assert result == {"status": "verified"}
    assert existing.status == "verified"
    db.commit.assert_called_once()


@pytest.mark.parametrize(
    "payload",
    [
        {
            "status": False,
            "data": {"identity": {"status": True}},
        },
        {
            "status": True,
            "data": {"identity": {"status": False}},
        },
        {
            "status": True,
            "data": {"identity": {}},
        },
        {
            "status": True,
            "data": {},
        },
    ],
)
def test_kyc_webhook_fails_incomplete_or_unsuccessful_verification(payload):
    existing = MagicMock()
    existing.status = "pending"

    db = make_db()
    db.query.return_value.filter.return_value.first.return_value = existing

    result = process_kyc_webhook(
        {
            "reference_id": "test-reference",
            "verification_status": "Completed",
            **payload,
        },
        db,
    )

    assert result == {"status": "failed"}
    assert existing.status == "failed"
    db.commit.assert_called_once()


@pytest.mark.parametrize("event_status", ["Failed", "Abandoned"])
def test_kyc_webhook_marks_failed_or_abandoned_session_failed(event_status):
    existing = MagicMock()
    existing.status = "pending"

    db = make_db()
    db.query.return_value.filter.return_value.first.return_value = existing

    result = process_kyc_webhook(
        {
            "reference_id": "test-reference",
            "verification_status": event_status,
        },
        db,
    )

    assert result == {"status": "failed"}
    db.commit.assert_called_once()


def test_kyc_webhook_does_not_downgrade_verified_user():
    existing = MagicMock()
    existing.status = "verified"

    db = make_db()
    db.query.return_value.filter.return_value.first.return_value = existing

    result = process_kyc_webhook(
        {
            "reference_id": "test-reference",
            "verification_status": "Failed",
        },
        db,
    )

    assert result == {"status": "already_verified"}
    db.commit.assert_not_called()


def test_kyc_webhook_rolls_back_on_commit_failure():
    existing = MagicMock()
    existing.status = "pending"

    db = make_db()
    db.query.return_value.filter.return_value.first.return_value = existing
    db.commit.side_effect = RuntimeError("Database failure")

    with pytest.raises(RuntimeError, match="Database failure"):
        process_kyc_webhook(
            {
                "reference_id": "test-reference",
                "verification_status": "Failed",
            },
            db,
        )

    db.rollback.assert_called_once()


def test_kyc_webhook_allows_data_entries_without_status():
    existing = MagicMock()
    existing.status = "pending"

    db = make_db()
    db.query.return_value.filter.return_value.first.return_value = existing

    result = process_kyc_webhook(
        {
            "reference_id": "test-reference",
            "verification_status": "Completed",
            "status": True,
            "data": {
                "identity": {"status": True},
                "selfie": {"status": True},
                "metadata": {"provider": "dojah"},
            },
            "aml": {"status": True},
        },
        db,
    )

    assert result == {"status": "verified"}


def test_kyc_webhook_rejects_failed_aml_check():
    existing = MagicMock()
    existing.status = "pending"

    db = make_db()
    db.query.return_value.filter.return_value.first.return_value = existing

    result = process_kyc_webhook(
        {
            "reference_id": "test-reference",
            "verification_status": "Completed",
            "status": True,
            "data": {
                "identity": {"status": True},
                "selfie": {"status": True},
            },
            "aml": {"status": False},
        },
        db,
    )

    assert result == {"status": "failed"}
    assert existing.status == "failed"
