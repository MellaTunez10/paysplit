from collections.abc import Generator
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models.beneficiary import Beneficiary
from app.models.user import User
from app.providers.monnify import MonnifyAPIError
from app.services.beneficiary import create_beneficiary


@pytest.fixture
def db() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    Base.metadata.create_all(engine)

    with Session(engine) as session:
        yield session

    Base.metadata.drop_all(engine)
    engine.dispose()


def create_test_user(db: Session, is_active: bool = True) -> User:
    user = User(
        id=uuid4(),
        email=f"{uuid4()}@example.com",
        full_name="Test User",
        phone_number=f"+234{uuid4().int % 10**10:010d}",
        is_active=is_active,
    )
    db.add(user)
    db.commit()
    return user


def mock_account_validation(**kwargs) -> dict:
    assert kwargs["account_number"] == "0123456789"
    assert kwargs["bank_code"] == "058"

    return {
        "accountNumber": "0123456789",
        "accountName": "Verified Account Name",
        "bankCode": "058",
        "bankName": "GTBank",
    }


def test_create_beneficiary_successfully(db: Session, monkeypatch):
    user = create_test_user(db)

    monkeypatch.setattr(
        "app.services.beneficiary.monnify.validate_bank_account",
        mock_account_validation,
    )

    beneficiary = create_beneficiary(
        user.id,
        "0123456789",
        "058",
        db,
    )

    saved = db.scalar(select(Beneficiary).where(Beneficiary.user_id == user.id))

    assert saved is not None
    assert saved.id == beneficiary.id
    assert saved.account_number == "0123456789"
    assert saved.account_name == "Verified Account Name"
    assert saved.bank_code == "058"
    assert saved.bank_name == "GTBank"
    assert saved.status == "ACTIVE"


def test_create_beneficiary_rejects_duplicate(db: Session, monkeypatch):
    user = create_test_user(db)

    existing = Beneficiary(
        user_id=user.id,
        account_number="0123456789",
        account_name="Verified Account Name",
        bank_code="058",
        bank_name="GTBank",
        status="ACTIVE",
    )
    db.add(existing)
    db.commit()

    monkeypatch.setattr(
        "app.services.beneficiary.monnify.validate_bank_account",
        lambda **kwargs: pytest.fail("Monnify must not be called"),
    )

    with pytest.raises(ValueError, match="already exists"):
        create_beneficiary(user.id, "0123456789", "058", db)


def test_create_beneficiary_rejects_inactive_user(
    db: Session,
    monkeypatch,
):
    user = create_test_user(db, is_active=False)

    monkeypatch.setattr(
        "app.services.beneficiary.monnify.validate_bank_account",
        lambda **kwargs: pytest.fail("Monnify must not be called"),
    )

    with pytest.raises(ValueError, match="Active customer account"):
        create_beneficiary(user.id, "0123456789", "058", db)


def test_create_beneficiary_rejects_unknown_user(
    db: Session,
    monkeypatch,
):
    monkeypatch.setattr(
        "app.services.beneficiary.monnify.validate_bank_account",
        lambda **kwargs: pytest.fail("Monnify must not be called"),
    )

    with pytest.raises(ValueError, match="Active customer account"):
        create_beneficiary(uuid4(), "0123456789", "058", db)


def test_create_beneficiary_uses_verified_provider_details(
    db: Session,
    monkeypatch,
):
    user = create_test_user(db)

    monkeypatch.setattr(
        "app.services.beneficiary.monnify.validate_bank_account",
        lambda **kwargs: {
            "accountNumber": "0123456789",
            "accountName": "Actual Account Holder",
            "bankCode": "058",
            "bankName": "GTBank",
        },
    )

    beneficiary = create_beneficiary(
        user.id,
        "0123456789",
        "058",
        db,
    )

    assert beneficiary.account_name == "Actual Account Holder"
    assert beneficiary.bank_name == "GTBank"


def test_create_beneficiary_propagates_provider_error(
    db: Session,
    monkeypatch,
):
    user = create_test_user(db)

    def mock_validation(**kwargs):
        raise MonnifyAPIError("Account validation failed")

    monkeypatch.setattr(
        "app.services.beneficiary.monnify.validate_bank_account",
        mock_validation,
    )

    with pytest.raises(MonnifyAPIError):
        create_beneficiary(user.id, "0123456789", "058", db)

    beneficiary = db.scalar(select(Beneficiary).where(Beneficiary.user_id == user.id))

    assert beneficiary is None
