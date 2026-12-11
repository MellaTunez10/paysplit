from collections.abc import Generator
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models.ledger import LedgerAccount
from app.models.user import User
from app.models.wallet import Wallet
from app.services.ledger import get_account_balance
from app.services.wallet import create_wallet, get_user_wallet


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
    )

    db.add(user)
    db.commit()

    return user


def test_create_wallet(db: Session):
    user = create_test_user(db)

    wallet = create_wallet(user.id, db)

    ledger_account = db.get(LedgerAccount, wallet.ledger_account_id)
    balance = get_account_balance(db, wallet.ledger_account_id)
    assert balance == 0

    assert wallet.user_id == user.id
    assert wallet.currency == "NGN"
    assert wallet.status == "ACTIVE"
    assert ledger_account is not None
    assert ledger_account.account_type == "LIABILITY"


def test_create_wallet_returns_existing_wallet(db: Session):
    user = create_test_user(db)

    first_wallet = create_wallet(user.id, db)
    second_wallet = create_wallet(user.id, db)

    wallets = db.scalars(select(Wallet).where(Wallet.user_id == user.id)).all()

    accounts = db.scalars(
        select(LedgerAccount).where(LedgerAccount.id == first_wallet.ledger_account_id)
    ).all()

    assert first_wallet.id == second_wallet.id
    assert len(wallets) == 1
    assert len(accounts) == 1


def test_different_users_get_separate_wallets_and_accounts(db: Session):
    first_user = create_test_user(db)
    second_user = create_test_user(db)

    first_wallet = create_wallet(first_user.id, db)
    second_wallet = create_wallet(second_user.id, db)

    assert first_wallet.id != second_wallet.id
    assert first_wallet.ledger_account_id != second_wallet.ledger_account_id


def test_different_users_get_separate_wallets(db: Session):
    first_user = create_test_user(db)
    second_user = create_test_user(db)

    first_wallet = create_wallet(first_user.id, db)
    second_wallet = create_wallet(second_user.id, db)

    assert first_wallet.id != second_wallet.id
    assert first_wallet.user_id != second_wallet.user_id
    assert first_wallet.ledger_account_id != second_wallet.ledger_account_id


def test_get_user_wallet_returns_ledger_balance(db: Session):
    user = create_test_user(db)
    wallet = create_wallet(user.id, db)

    result = get_user_wallet(user.id, db)

    assert result["id"] == wallet.id
    assert result["currency"] == "NGN"
    assert result["status"] == "ACTIVE"
    assert result["balance_kobo"] == 0


def test_get_user_wallet_rejects_missing_wallet(db: Session):
    user = create_test_user(db)

    with pytest.raises(ValueError, match="Wallet not found"):
        get_user_wallet(user.id, db)
