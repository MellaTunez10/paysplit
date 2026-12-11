from collections.abc import Generator
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models.kyc import KYCVerification
from app.models.reserved_account import ReservedAccount, ReservedBankAccount
from app.models.user import User
from app.providers.monnify import MonnifyAPIError
from app.services.reserved_account import create_reserved_account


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


def create_test_user(db: Session) -> User:
    user = User(
        id=uuid4(),
        email=f"{uuid4()}@example.com",
        full_name="Test User",
        phone_number=f"+234{uuid4().int % 10**10:010d}",
        is_active=True,
    )
    db.add(user)
    db.commit()
    return user


def create_verified_kyc(
    db: Session,
    user: User,
    method: str = "bvn",
) -> KYCVerification:
    verification = KYCVerification(
        user_id=user.id,
        method=method,
        status="verified",
        id_last4="2222",
    )
    db.add(verification)
    db.commit()
    return verification


def mock_reserved_account(**kwargs) -> dict:
    assert kwargs["account_reference"].startswith("PS-")
    assert kwargs["account_name"] == "Test User"
    assert kwargs["customer_email"].endswith("@example.com")
    assert kwargs["identity_method"] == "bvn"
    assert kwargs["identity_number"] == "22222222222"

    return {
        "accountReference": kwargs["account_reference"],
        "reservationReference": "RES-001",
        "status": "ACTIVE",
        "accounts": [
            {
                "bankCode": "058",
                "bankName": "GTBank",
                "accountNumber": "0123456789",
                "accountName": "Test User",
            },
            {
                "bankCode": "044",
                "bankName": "Access Bank",
                "accountNumber": "0987654321",
                "accountName": "Test User",
            },
        ],
    }


def test_create_reserved_account_successfully(db: Session, monkeypatch):
    user = create_test_user(db)
    create_verified_kyc(db, user)

    monkeypatch.setattr(
        "app.services.reserved_account.monnify.create_reserved_account",
        mock_reserved_account,
    )

    result = create_reserved_account(user.id, "22222222222", db)

    reserved = db.scalar(
        select(ReservedAccount).where(ReservedAccount.user_id == user.id)
    )
    accounts = db.scalars(
        select(ReservedBankAccount).where(
            ReservedBankAccount.reserved_account_id == reserved.id
        )
    ).all()

    assert reserved is not None
    assert reserved.status == "ACTIVE"
    assert reserved.reservation_reference == "RES-001"
    assert len(accounts) == 2

    assert result["account_reference"] == reserved.account_reference
    assert result["reservation_reference"] == "RES-001"
    assert result["status"] == "ACTIVE"
    assert len(result["accounts"]) == 2
    assert result["accounts"][0]["bank_name"] == "GTBank"


@pytest.mark.parametrize(
    "identity_number",
    [
        "",
        "1234567890",
        "123456789012",
        "1234567890A",
    ],
)
def test_create_reserved_account_rejects_invalid_identity_number(
    db: Session,
    identity_number: str,
):
    user = create_test_user(db)

    with pytest.raises(ValueError, match="exactly 11 digits"):
        create_reserved_account(user.id, identity_number, db)


def test_create_reserved_account_requires_verified_kyc(
    db: Session,
    monkeypatch,
):
    user = create_test_user(db)

    monkeypatch.setattr(
        "app.services.reserved_account.monnify.create_reserved_account",
        lambda **kwargs: pytest.fail("Monnify must not be called"),
    )

    with pytest.raises(ValueError, match="Complete KYC verification"):
        create_reserved_account(user.id, "22222222222", db)


def test_create_reserved_account_rejects_identity_mismatch(
    db: Session,
    monkeypatch,
):
    user = create_test_user(db)
    create_verified_kyc(db, user)

    monkeypatch.setattr(
        "app.services.reserved_account.monnify.create_reserved_account",
        lambda **kwargs: pytest.fail("Monnify must not be called"),
    )

    with pytest.raises(ValueError, match="does not match verified KYC"):
        create_reserved_account(user.id, "33333333333", db)


def test_create_reserved_account_rejects_existing_account(
    db: Session,
    monkeypatch,
):
    user = create_test_user(db)
    create_verified_kyc(db, user)

    existing = ReservedAccount(
        user_id=user.id,
        account_reference="PS-EXISTING",
        reservation_reference="RES-EXISTING",
        status="ACTIVE",
    )
    db.add(existing)
    db.commit()

    monkeypatch.setattr(
        "app.services.reserved_account.monnify.create_reserved_account",
        lambda **kwargs: pytest.fail("Monnify must not be called"),
    )

    with pytest.raises(ValueError, match="already exists"):
        create_reserved_account(user.id, "22222222222", db)


def test_create_reserved_account_rejects_inactive_user(
    db: Session,
    monkeypatch,
):
    user = create_test_user(db)
    user.is_active = False
    create_verified_kyc(db, user)
    db.commit()

    monkeypatch.setattr(
        "app.services.reserved_account.monnify.create_reserved_account",
        lambda **kwargs: pytest.fail("Monnify must not be called"),
    )

    with pytest.raises(ValueError, match="Active customer account"):
        create_reserved_account(user.id, "22222222222", db)


def test_create_reserved_account_supports_nin(db: Session, monkeypatch):
    user = create_test_user(db)
    create_verified_kyc(db, user, method="nin")

    def mock_create(**kwargs):
        assert kwargs["identity_method"] == "nin"
        return {
            "accountReference": kwargs["account_reference"],
            "reservationReference": "RES-NIN-001",
            "status": "ACTIVE",
            "accounts": [
                {
                    "bankCode": "058",
                    "bankName": "GTBank",
                    "accountNumber": "0123456789",
                    "accountName": "Test User",
                }
            ],
        }

    monkeypatch.setattr(
        "app.services.reserved_account.monnify.create_reserved_account",
        mock_create,
    )

    result = create_reserved_account(user.id, "22222222222", db)

    assert result["reservation_reference"] == "RES-NIN-001"


def test_create_reserved_account_propagates_provider_error(
    db: Session,
    monkeypatch,
):
    user = create_test_user(db)
    create_verified_kyc(db, user)

    def mock_create(**kwargs):
        raise MonnifyAPIError("Provider rejected request")

    monkeypatch.setattr(
        "app.services.reserved_account.monnify.create_reserved_account",
        mock_create,
    )

    with pytest.raises(MonnifyAPIError):
        create_reserved_account(user.id, "22222222222", db)

    reserved = db.scalar(
        select(ReservedAccount).where(ReservedAccount.user_id == user.id)
    )
    assert reserved is None


def test_create_reserved_account_rejects_mismatched_provider_reference(
    db: Session,
    monkeypatch,
):
    user = create_test_user(db)
    create_verified_kyc(db, user)

    monkeypatch.setattr(
        "app.services.reserved_account.monnify.create_reserved_account",
        lambda **kwargs: {
            "accountReference": "PS-WRONG-REFERENCE",
            "reservationReference": "RES-001",
            "status": "ACTIVE",
            "accounts": [
                {
                    "bankCode": "058",
                    "bankName": "GTBank",
                    "accountNumber": "0123456789",
                    "accountName": "Test User",
                }
            ],
        },
    )

    with pytest.raises(ValueError, match="mismatched account reference"):
        create_reserved_account(user.id, "22222222222", db)

    reserved = db.scalar(
        select(ReservedAccount).where(ReservedAccount.user_id == user.id)
    )
    assert reserved is None
