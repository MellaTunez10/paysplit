from collections.abc import Generator

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models.ledger import LedgerAccount
from app.services.ledger_accounts import get_or_create_monnify_clearing_account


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


def test_create_monnify_clearing_account(db: Session):
    account = get_or_create_monnify_clearing_account(db)

    assert account.code == "MONNIFY_CLEARING"
    assert account.name == "Monnify Clearing Account"
    assert account.account_type == "ASSET"

    db.commit()

    saved_account = db.scalar(
        select(LedgerAccount).where(LedgerAccount.code == "MONNIFY_CLEARING")
    )

    assert saved_account is not None
    assert saved_account.id == account.id


def test_get_existing_monnify_clearing_account(db: Session):
    existing_account = LedgerAccount(
        code="MONNIFY_CLEARING",
        name="Monnify Clearing Account",
        account_type="ASSET",
    )
    db.add(existing_account)
    db.commit()

    account = get_or_create_monnify_clearing_account(db)

    assert account.id == existing_account.id


def test_reject_monnify_clearing_account_with_wrong_type(db: Session):
    existing_account = LedgerAccount(
        code="MONNIFY_CLEARING",
        name="Incorrect Clearing Account",
        account_type="LIABILITY",
    )
    db.add(existing_account)
    db.commit()

    with pytest.raises(ValueError, match="must be an ASSET account"):
        get_or_create_monnify_clearing_account(db)
