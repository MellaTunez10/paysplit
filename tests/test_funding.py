from collections.abc import Generator
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models.journal_entry import JournalEntry
from app.models.ledger_posting import LedgerPosting
from app.models.user import User
from app.models.wallet import Wallet
from app.models.wallet_funding import WalletFunding
from app.providers.monnify import (
    MonnifyAPIError,
    MonnifyTimeoutError,
    MonnifyUnavailableError,
)
from app.services.funding import (
    create_funding,
    process_funding_webhook,
    verify_funding,
)
from app.services.ledger import get_account_balance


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


def create_pending_funding(
    db: Session,
    user: User,
    monkeypatch,
) -> WalletFunding:
    def mock_initialize_transaction(**kwargs) -> dict:
        return {
            "transactionReference": "MNFY-TRANSACTION-123",
            "paymentReference": kwargs["payment_reference"],
            "checkoutUrl": "https://sandbox.monnify.com/checkout/example",
        }

    monkeypatch.setattr(
        "app.services.funding.monnify.initialize_transaction",
        mock_initialize_transaction,
    )

    result = create_funding(user.id, 500_000, db)

    return db.scalar(
        select(WalletFunding).where(
            WalletFunding.payment_reference == result["payment_reference"]
        )
    )


def test_create_funding_successfully(db: Session, monkeypatch):
    user = create_test_user(db)

    def mock_initialize_transaction(
        amount_kobo: int,
        customer_name: str,
        customer_email: str,
        payment_reference: str,
    ) -> dict:
        assert amount_kobo == 500_000
        assert customer_name == user.full_name
        assert customer_email == user.email

        return {
            "transactionReference": "MNFY-TRANSACTION-123",
            "paymentReference": payment_reference,
            "checkoutUrl": "https://sandbox.monnify.com/checkout/example",
        }

    monkeypatch.setattr(
        "app.services.funding.monnify.initialize_transaction",
        mock_initialize_transaction,
    )

    result = create_funding(user.id, 500_000, db)

    funding = db.scalar(
        select(WalletFunding).where(
            WalletFunding.payment_reference == result["payment_reference"]
        )
    )

    wallet = db.scalar(select(Wallet).where(Wallet.user_id == user.id))
    balance = get_account_balance(db, wallet.ledger_account_id)
    assert balance == 0

    assert funding is not None
    assert wallet is not None
    assert funding.wallet_id == wallet.id
    assert funding.amount_kobo == 500_000
    assert funding.currency == "NGN"
    assert funding.status == "PENDING"
    assert funding.transaction_reference == "MNFY-TRANSACTION-123"

    assert result["checkout_url"] == ("https://sandbox.monnify.com/checkout/example")
    assert result["amount_kobo"] == 500_000
    assert result["currency"] == "NGN"
    assert result["status"] == "PENDING"


def test_create_funding_rejects_missing_frontend_url(
    db: Session,
    monkeypatch,
):
    user = create_test_user(db)

    monkeypatch.setattr(
        "app.services.funding.settings.FRONTEND_URL",
        "",
    )
    monkeypatch.setattr(
        "app.services.funding.monnify.initialize_transaction",
        lambda **kwargs: pytest.fail("Monnify must not be called"),
    )

    with pytest.raises(
        MonnifyUnavailableError,
        match="frontend redirect URL",
    ):
        create_funding(user.id, 500_000, db)

    funding = db.scalar(select(WalletFunding))

    assert funding is None


@pytest.mark.parametrize(
    "amount_kobo",
    [0, -100, True, 500.5, "500000"],
)
def test_create_funding_rejects_invalid_amounts(
    db: Session,
    amount_kobo,
):
    user = create_test_user(db)

    with pytest.raises(ValueError, match="positive integer"):
        create_funding(user.id, amount_kobo, db)


def test_create_funding_rejects_unknown_user(db: Session):
    with pytest.raises(ValueError, match="Active customer account not found"):
        create_funding(uuid4(), 500_000, db)


def test_create_funding_rejects_inactive_user(db: Session):
    user = create_test_user(db)
    user.is_active = False
    db.commit()

    with pytest.raises(ValueError, match="Active customer account not found"):
        create_funding(user.id, 500_000, db)


def test_create_funding_rejects_frozen_wallet(db: Session, monkeypatch):
    user = create_test_user(db)

    from app.services.wallet import create_wallet

    wallet = create_wallet(user.id, db)
    wallet.status = "FROZEN"
    db.commit()

    with pytest.raises(ValueError, match="Wallet is not active"):
        create_funding(user.id, 500_000, db)

    monkeypatch.setattr(
        "app.services.funding.monnify.initialize_transaction",
        lambda **kwargs: pytest.fail("Monnify must not be called"),
    )


def test_create_funding_marks_record_failed_on_api_error(
    db: Session,
    monkeypatch,
):
    user = create_test_user(db)

    def mock_initialize_transaction(**kwargs):
        raise MonnifyAPIError("Transaction initialization rejected")

    monkeypatch.setattr(
        "app.services.funding.monnify.initialize_transaction",
        mock_initialize_transaction,
    )

    with pytest.raises(MonnifyAPIError):
        create_funding(user.id, 500_000, db)

    funding = db.scalar(
        select(WalletFunding).where(
            WalletFunding.wallet_id
            == (db.scalar(select(Wallet).where(Wallet.user_id == user.id)).id)
        )
    )

    assert funding is not None
    assert funding.status == "FAILED"


@pytest.mark.parametrize(
    "provider_error",
    [
        MonnifyTimeoutError("Request timed out"),
        MonnifyUnavailableError("Connection failed"),
    ],
)
def test_create_funding_keeps_pending_on_uncertain_failure(
    db: Session,
    monkeypatch,
    provider_error,
):
    user = create_test_user(db)

    def mock_initialize_transaction(**kwargs):
        raise provider_error

    monkeypatch.setattr(
        "app.services.funding.monnify.initialize_transaction",
        mock_initialize_transaction,
    )

    with pytest.raises(type(provider_error)):
        create_funding(user.id, 500_000, db)

    funding = db.scalar(
        select(WalletFunding).where(
            WalletFunding.wallet_id
            == (db.scalar(select(Wallet).where(Wallet.user_id == user.id)).id)
        )
    )

    assert funding is not None
    assert funding.status == "PENDING"


def test_verify_funding_successfully(db: Session, monkeypatch):
    user = create_test_user(db)
    funding = create_pending_funding(db, user, monkeypatch)

    def mock_verify_transaction(payment_reference: str) -> dict:
        assert payment_reference == funding.payment_reference

        return {
            "transactionReference": "MNFY-TRANSACTION-123",
            "paymentReference": payment_reference,
            "paymentStatus": "PAID",
            "amountPaid": "5000.00",
            "currency": "NGN",
        }

    monkeypatch.setattr(
        "app.services.funding.monnify.verify_transaction",
        mock_verify_transaction,
    )

    result = verify_funding(user.id, funding.payment_reference, db)

    wallet = db.scalar(select(Wallet).where(Wallet.user_id == user.id))

    clearing_account = db.scalar(
        select(LedgerPosting.account_id)
        .join(JournalEntry)
        .where(
            JournalEntry.reference == f"WALLET_FUNDING:{funding.payment_reference}",
            LedgerPosting.entry_type == "DEBIT",
        )
    )

    journal = db.scalar(
        select(JournalEntry).where(
            JournalEntry.reference == f"WALLET_FUNDING:{funding.payment_reference}"
        )
    )

    assert result.status == "PAID"
    assert result.transaction_reference == "MNFY-TRANSACTION-123"
    assert result.paid_at is not None

    assert wallet is not None
    assert get_account_balance(db, wallet.ledger_account_id) == 500_000

    assert clearing_account is not None
    assert journal is not None

    postings = db.scalars(
        select(LedgerPosting).where(LedgerPosting.journal_entry_id == journal.id)
    ).all()

    assert len(postings) == 2
    assert sum(p.amount_kobo for p in postings if p.entry_type == "DEBIT") == 500_000
    assert sum(p.amount_kobo for p in postings if p.entry_type == "CREDIT") == 500_000


def test_verify_funding_does_not_credit_wallet_twice(db: Session, monkeypatch):
    user = create_test_user(db)
    funding = create_pending_funding(db, user, monkeypatch)

    calls = 0

    def mock_verify_transaction(payment_reference: str) -> dict:
        nonlocal calls
        calls += 1

        return {
            "transactionReference": "MNFY-TRANSACTION-123",
            "paymentReference": payment_reference,
            "paymentStatus": "PAID",
            "amountPaid": "5000.00",
            "currency": "NGN",
        }

    monkeypatch.setattr(
        "app.services.funding.monnify.verify_transaction",
        mock_verify_transaction,
    )

    first_result = verify_funding(user.id, funding.payment_reference, db)
    second_result = verify_funding(user.id, funding.payment_reference, db)

    wallet = db.scalar(select(Wallet).where(Wallet.user_id == user.id))

    journal_entries = db.scalars(
        select(JournalEntry).where(
            JournalEntry.reference == f"WALLET_FUNDING:{funding.payment_reference}"
        )
    ).all()

    assert first_result.status == "PAID"
    assert second_result.status == "PAID"
    assert calls == 1

    assert wallet is not None
    assert get_account_balance(db, wallet.ledger_account_id) == 500_000
    assert len(journal_entries) == 1


def test_verify_funding_rejects_another_users_funding(
    db: Session,
    monkeypatch,
):
    owner = create_test_user(db)
    another_user = create_test_user(db)

    funding = create_pending_funding(db, owner, monkeypatch)

    monkeypatch.setattr(
        "app.services.funding.monnify.verify_transaction",
        lambda **kwargs: pytest.fail("Monnify must not be called"),
    )

    with pytest.raises(ValueError, match="Funding record not found"):
        verify_funding(another_user.id, funding.payment_reference, db)

    db.refresh(funding)
    assert funding.status == "PENDING"


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (
            {
                "paymentStatus": "PENDING",
                "amountPaid": "5000.00",
                "currency": "NGN",
            },
            "Payment has not been completed",
        ),
        (
            {
                "paymentStatus": "PAID",
                "amountPaid": "5000.00",
                "currency": "USD",
            },
            "Payment currency does not match",
        ),
        (
            {
                "paymentStatus": "PAID",
                "amountPaid": "4500.00",
                "currency": "NGN",
            },
            "Payment amount does not match",
        ),
    ],
)
def test_verify_funding_rejects_invalid_payment_details(
    db: Session,
    monkeypatch,
    response: dict,
    error: str,
):
    user = create_test_user(db)
    funding = create_pending_funding(db, user, monkeypatch)

    def mock_verify_transaction(payment_reference: str) -> dict:
        return {
            "transactionReference": "MNFY-TRANSACTION-123",
            "paymentReference": payment_reference,
            **response,
        }

    monkeypatch.setattr(
        "app.services.funding.monnify.verify_transaction",
        mock_verify_transaction,
    )

    with pytest.raises(ValueError, match=error):
        verify_funding(user.id, funding.payment_reference, db)

    db.refresh(funding)
    assert funding.status == "PENDING"

    journal = db.scalar(
        select(JournalEntry).where(
            JournalEntry.reference == f"WALLET_FUNDING:{funding.payment_reference}"
        )
    )
    assert journal is None


def test_verify_funding_rejects_mismatched_payment_reference(
    db: Session,
    monkeypatch,
):
    user = create_test_user(db)
    funding = create_pending_funding(db, user, monkeypatch)

    monkeypatch.setattr(
        "app.services.funding.monnify.verify_transaction",
        lambda payment_reference: {
            "transactionReference": "MNFY-TRANSACTION-123",
            "paymentReference": "PSF-WRONG-REFERENCE",
            "paymentStatus": "PAID",
            "amountPaid": "5000.00",
            "currency": "NGN",
        },
    )

    with pytest.raises(ValueError, match="mismatched payment reference"):
        verify_funding(user.id, funding.payment_reference, db)

    db.refresh(funding)
    assert funding.status == "PENDING"


@pytest.mark.parametrize(
    "provider_error",
    [
        MonnifyTimeoutError("Request timed out"),
        MonnifyUnavailableError("Connection failed"),
    ],
)
def test_verify_funding_keeps_pending_on_provider_failure(
    db: Session,
    monkeypatch,
    provider_error,
):
    user = create_test_user(db)
    funding = create_pending_funding(db, user, monkeypatch)

    def mock_verify_transaction(payment_reference: str) -> dict:
        raise provider_error

    monkeypatch.setattr(
        "app.services.funding.monnify.verify_transaction",
        mock_verify_transaction,
    )

    with pytest.raises(type(provider_error)):
        verify_funding(user.id, funding.payment_reference, db)

    db.refresh(funding)
    assert funding.status == "PENDING"

    journal = db.scalar(
        select(JournalEntry).where(
            JournalEntry.reference == f"WALLET_FUNDING:{funding.payment_reference}"
        )
    )
    assert journal is None


def test_verify_funding_rejects_mismatched_transaction_reference(
    db: Session,
    monkeypatch,
):
    user = create_test_user(db)
    funding = create_pending_funding(db, user, monkeypatch)

    monkeypatch.setattr(
        "app.services.funding.monnify.verify_transaction",
        lambda payment_reference: {
            "transactionReference": "MNFY-DIFFERENT-TRANSACTION",
            "paymentReference": payment_reference,
            "paymentStatus": "PAID",
            "amountPaid": "5000.00",
            "currency": "NGN",
        },
    )

    with pytest.raises(ValueError, match="mismatched transaction reference"):
        verify_funding(user.id, funding.payment_reference, db)

    db.refresh(funding)
    assert funding.status == "PENDING"


def test_verify_funding_rejects_unknown_reference(db: Session):
    with pytest.raises(ValueError, match="Funding record not found"):
        verify_funding(uuid4(), "PSF-UNKNOWN-REFERENCE", db)


def test_verify_funding_rejects_failed_funding(db: Session, monkeypatch):
    user = create_test_user(db)
    funding = create_pending_funding(db, user, monkeypatch)

    funding.status = "FAILED"
    db.commit()

    monkeypatch.setattr(
        "app.services.funding.monnify.verify_transaction",
        lambda **kwargs: pytest.fail("Monnify must not be called"),
    )

    with pytest.raises(ValueError, match="Funding is not pending"):
        verify_funding(user.id, funding.payment_reference, db)


def test_verify_funding_rejects_frozen_wallet(db: Session, monkeypatch):
    user = create_test_user(db)
    funding = create_pending_funding(db, user, monkeypatch)

    wallet = db.scalar(select(Wallet).where(Wallet.user_id == user.id))
    assert wallet is not None

    wallet.status = "FROZEN"
    db.commit()

    monkeypatch.setattr(
        "app.services.funding.monnify.verify_transaction",
        lambda **kwargs: pytest.fail("Monnify must not be called"),
    )

    with pytest.raises(ValueError, match="Wallet is not active"):
        verify_funding(user.id, funding.payment_reference, db)


def test_verify_funding_rejects_invalid_payment_amount(
    db: Session,
    monkeypatch,
):
    user = create_test_user(db)
    funding = create_pending_funding(db, user, monkeypatch)

    monkeypatch.setattr(
        "app.services.funding.monnify.verify_transaction",
        lambda payment_reference: {
            "transactionReference": "MNFY-TRANSACTION-123",
            "paymentReference": payment_reference,
            "paymentStatus": "PAID",
            "amountPaid": "not-a-number",
            "currency": "NGN",
        },
    )

    with pytest.raises(ValueError, match="invalid payment amount"):
        verify_funding(user.id, funding.payment_reference, db)

    db.refresh(funding)
    assert funding.status == "PENDING"


def test_verify_funding_rejects_wallet_currency_mismatch(
    db: Session,
    monkeypatch,
):
    user = create_test_user(db)
    funding = create_pending_funding(db, user, monkeypatch)

    wallet = db.scalar(select(Wallet).where(Wallet.user_id == user.id))
    assert wallet is not None

    wallet.currency = "USD"
    db.commit()

    monkeypatch.setattr(
        "app.services.funding.monnify.verify_transaction",
        lambda payment_reference: {
            "transactionReference": "MNFY-TRANSACTION-123",
            "paymentReference": payment_reference,
            "paymentStatus": "PAID",
            "amountPaid": "5000.00",
            "currency": "NGN",
        },
    )

    with pytest.raises(ValueError, match="Wallet currency does not match"):
        verify_funding(user.id, funding.payment_reference, db)

    db.refresh(funding)
    assert funding.status == "PENDING"


def test_verify_funding_rolls_back_when_ledger_posting_fails(
    db: Session,
    monkeypatch,
):
    user = create_test_user(db)
    funding = create_pending_funding(db, user, monkeypatch)

    monkeypatch.setattr(
        "app.services.funding.monnify.verify_transaction",
        lambda payment_reference: {
            "transactionReference": "MNFY-TRANSACTION-123",
            "paymentReference": payment_reference,
            "paymentStatus": "PAID",
            "amountPaid": "5000.00",
            "currency": "NGN",
        },
    )

    def mock_post_entry(**kwargs):
        raise RuntimeError("Ledger posting failed")

    monkeypatch.setattr(
        "app.services.funding.post_entry",
        mock_post_entry,
    )

    with pytest.raises(RuntimeError, match="Ledger posting failed"):
        verify_funding(user.id, funding.payment_reference, db)

    db.refresh(funding)
    assert funding.status == "PENDING"
    assert funding.paid_at is None

    journal = db.scalar(
        select(JournalEntry).where(
            JournalEntry.reference == f"WALLET_FUNDING:{funding.payment_reference}"
        )
    )
    assert journal is None

    wallet = db.scalar(select(Wallet).where(Wallet.user_id == user.id))
    assert wallet is not None
    assert get_account_balance(db, wallet.ledger_account_id) == 0


def test_process_funding_webhook_successfully(db: Session, monkeypatch):
    user = create_test_user(db)
    funding = create_pending_funding(db, user, monkeypatch)

    def mock_verify_funding(
        user_id,
        payment_reference,
        db,
    ):
        assert user_id == user.id
        assert payment_reference == funding.payment_reference
        assert db is not None
        return funding

    monkeypatch.setattr(
        "app.services.funding.verify_funding",
        mock_verify_funding,
    )

    result = process_funding_webhook(
        funding.payment_reference,
        db,
    )

    assert result is funding


def test_process_funding_webhook_rejects_unknown_reference(
    db: Session,
    monkeypatch,
):
    monkeypatch.setattr(
        "app.services.funding.verify_funding",
        lambda **kwargs: pytest.fail("Verification must not be called"),
    )

    with pytest.raises(ValueError, match="Funding record not found"):
        process_funding_webhook("PSF-UNKNOWN-REFERENCE", db)


def test_process_funding_webhook_rejects_empty_reference(
    db: Session,
    monkeypatch,
):
    monkeypatch.setattr(
        "app.services.funding.verify_funding",
        lambda **kwargs: pytest.fail("Verification must not be called"),
    )

    with pytest.raises(ValueError, match="Payment reference is required"):
        process_funding_webhook("", db)
