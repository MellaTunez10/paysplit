from unittest.mock import MagicMock, patch
from uuid import uuid4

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
