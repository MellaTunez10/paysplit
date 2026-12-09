from collections.abc import Generator
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models.journal_entry import JournalEntry
from app.models.ledger import LedgerAccount
from app.models.ledger_posting import LedgerPosting
from app.services.ledger import get_account_balance, post_entry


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


def create_accounts(db: Session) -> tuple[LedgerAccount, LedgerAccount]:
    clearing = LedgerAccount(
        code="CASH_CLEARING",
        name="Payment Clearing",
        account_type="ASSET",
    )

    wallet = LedgerAccount(
        code="WALLET_LIABILITY",
        name="Customer Wallet Liability",
        account_type="LIABILITY",
    )

    db.add_all([clearing, wallet])
    db.commit()

    return clearing, wallet


def test_post_balanced_entry(db: Session):
    clearing, wallet = create_accounts(db)

    entry = post_entry(
        db=db,
        reference=f"DEP-{uuid4()}",
        description="Customer wallet funding",
        postings=[
            {
                "account_id": clearing.id,
                "entry_type": "DEBIT",
                "amount_kobo": 1_000_000,
            },
            {
                "account_id": wallet.id,
                "entry_type": "CREDIT",
                "amount_kobo": 1_000_000,
            },
        ],
    )

    saved_postings = db.scalars(
        select(LedgerPosting).where(LedgerPosting.journal_entry_id == entry.id)
    ).all()

    assert entry.description == "Customer wallet funding"
    assert len(saved_postings) == 2
    assert (
        sum(p.amount_kobo for p in saved_postings if p.entry_type == "DEBIT")
        == 1_000_000
    )
    assert (
        sum(p.amount_kobo for p in saved_postings if p.entry_type == "CREDIT")
        == 1_000_000
    )


def test_rejects_unbalanced_entry(db: Session):
    clearing, wallet = create_accounts(db)

    with pytest.raises(
        ValueError,
        match="Total debits must equal total credits",
    ):
        post_entry(
            db=db,
            reference="DEP-UNBALANCED",
            description="Unbalanced deposit",
            postings=[
                {
                    "account_id": clearing.id,
                    "entry_type": "DEBIT",
                    "amount_kobo": 1_000_000,
                },
                {
                    "account_id": wallet.id,
                    "entry_type": "CREDIT",
                    "amount_kobo": 900_000,
                },
            ],
        )

    assert db.scalars(select(JournalEntry)).all() == []


def test_rejects_single_posting(db: Session):
    clearing, _ = create_accounts(db)

    with pytest.raises(
        ValueError,
        match="at least two postings",
    ):
        post_entry(
            db=db,
            reference="DEP-SINGLE",
            description="Incomplete deposit",
            postings=[
                {
                    "account_id": clearing.id,
                    "entry_type": "DEBIT",
                    "amount_kobo": 1_000_000,
                },
            ],
        )


def test_rejects_nonexistent_account(db: Session):
    clearing, _ = create_accounts(db)

    with pytest.raises(
        ValueError,
        match="ledger accounts do not exist",
    ):
        post_entry(
            db=db,
            reference="DEP-INVALID",
            description="Invalid account deposit",
            postings=[
                {
                    "account_id": clearing.id,
                    "entry_type": "DEBIT",
                    "amount_kobo": 1_000_000,
                },
                {
                    "account_id": uuid4(),
                    "entry_type": "CREDIT",
                    "amount_kobo": 1_000_000,
                },
            ],
        )

    assert db.scalars(select(JournalEntry)).all() == []


def test_asset_account_balance(db: Session):
    clearing, wallet = create_accounts(db)

    post_entry(
        db=db,
        reference="DEP-ASSET-001",
        description="Customer deposit",
        postings=[
            {
                "account_id": clearing.id,
                "entry_type": "DEBIT",
                "amount_kobo": 1_000_000,
            },
            {
                "account_id": wallet.id,
                "entry_type": "CREDIT",
                "amount_kobo": 1_000_000,
            },
        ],
    )

    assert get_account_balance(db, clearing.id) == 1_000_000


def test_liability_account_balance(db: Session):
    clearing, wallet = create_accounts(db)

    post_entry(
        db=db,
        reference="DEP-LIABILITY-001",
        description="Customer deposit",
        postings=[
            {
                "account_id": clearing.id,
                "entry_type": "DEBIT",
                "amount_kobo": 1_000_000,
            },
            {
                "account_id": wallet.id,
                "entry_type": "CREDIT",
                "amount_kobo": 1_000_000,
            },
        ],
    )

    assert get_account_balance(db, wallet.id) == 1_000_000
