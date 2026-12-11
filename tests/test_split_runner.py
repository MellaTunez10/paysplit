from collections.abc import Generator
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models.beneficiary import Beneficiary
from app.models.journal_entry import JournalEntry
from app.models.ledger import LedgerAccount
from app.models.ledger_posting import LedgerPosting
from app.models.split_rule import SplitRule
from app.models.split_run import SplitAllocation, SplitRun
from app.models.user import User
from app.models.wallet import Wallet
from app.models.wallet_funding import WalletFunding
from app.services.ledger import get_account_balance, post_entry
from app.services.split_runner import run_split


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
    db.flush()
    return user


def create_test_beneficiary(
    db: Session,
    user_id,
    account_number: str = "0123456789",
    status: str = "ACTIVE",
) -> Beneficiary:
    beneficiary = Beneficiary(
        user_id=user_id,
        account_number=account_number,
        account_name="Test Beneficiary",
        bank_code="058",
        bank_name="GTBank",
        status=status,
    )
    db.add(beneficiary)
    db.flush()
    return beneficiary


def create_funded_wallet(
    db: Session,
    amount_kobo: int = 1_000_000,
    funding_status: str = "PAID",
) -> tuple[User, Wallet, WalletFunding]:
    user = create_test_user(db)

    wallet_account = LedgerAccount(
        code=f"WALLET_{user.id.hex}",
        name="Customer Wallet",
        account_type="LIABILITY",
    )
    clearing_account = LedgerAccount(
        code=f"CLEARING_{user.id.hex}",
        name="Funding Clearing",
        account_type="ASSET",
    )

    db.add_all([wallet_account, clearing_account])
    db.flush()

    wallet = Wallet(
        user_id=user.id,
        ledger_account_id=wallet_account.id,
        currency="NGN",
        status="ACTIVE",
    )
    db.add(wallet)
    db.flush()

    funding = WalletFunding(
        wallet_id=wallet.id,
        payment_reference=f"PAY-{uuid4().hex}",
        transaction_reference=f"TXN-{uuid4().hex}",
        amount_kobo=amount_kobo,
        currency="NGN",
        status=funding_status,
    )
    db.add(funding)
    db.flush()

    if funding_status == "PAID":
        post_entry(
            db,
            reference=f"FUNDING:{funding.payment_reference}",
            description="Test wallet funding",
            postings=[
                {
                    "account_id": clearing_account.id,
                    "entry_type": "DEBIT",
                    "amount_kobo": amount_kobo,
                },
                {
                    "account_id": wallet_account.id,
                    "entry_type": "CREDIT",
                    "amount_kobo": amount_kobo,
                },
            ],
            commit=False,
        )

    db.commit()
    return user, wallet, funding


def create_test_rule(
    db: Session,
    user_id,
    beneficiary_id,
    value: int,
    priority: int = 0,
    method: str = "fixed",
    is_active: bool = True,
) -> SplitRule:
    rule = SplitRule(
        user_id=user_id,
        beneficiary_id=beneficiary_id,
        method=method,
        value=value,
        priority=priority,
        is_active=is_active,
    )
    db.add(rule)
    db.commit()
    return rule


def test_run_split_allocates_funds_and_posts_ledger_entry(db: Session):
    user, wallet, funding = create_funded_wallet(db)
    beneficiary = create_test_beneficiary(db, user.id)

    create_test_rule(
        db,
        user.id,
        beneficiary.id,
        value=300_000,
    )

    run = run_split(funding.id, db)

    assert run.funding_id == funding.id
    assert run.wallet_id == wallet.id
    assert run.amount_kobo == 1_000_000
    assert run.allocated_kobo == 300_000
    assert run.remaining_kobo == 700_000
    assert run.status == "COMPLETED"
    assert run.journal_entry_id is not None

    allocation = db.scalar(
        select(SplitAllocation).where(SplitAllocation.split_run_id == run.id)
    )

    assert allocation is not None
    assert allocation.beneficiary_id == beneficiary.id
    assert allocation.requested_kobo == 300_000
    assert allocation.allocated_kobo == 300_000
    assert allocation.skip_reason is None
    assert allocation.account_name == beneficiary.account_name
    assert allocation.account_number == beneficiary.account_number

    wallet_balance = get_account_balance(db, wallet.ledger_account_id)
    assert wallet_balance == 700_000

    journal = db.get(JournalEntry, run.journal_entry_id)
    postings = db.scalars(
        select(LedgerPosting).where(
            LedgerPosting.journal_entry_id == run.journal_entry_id
        )
    ).all()

    assert journal is not None
    assert len(postings) == 2
    assert sum(p.amount_kobo for p in postings if p.entry_type == "DEBIT") == 300_000
    assert sum(p.amount_kobo for p in postings if p.entry_type == "CREDIT") == 300_000


def test_run_split_skips_rule_when_funds_are_insufficient(db: Session):
    user, _, funding = create_funded_wallet(db, amount_kobo=500_000)

    first = create_test_beneficiary(
        db,
        user.id,
        account_number="0123456789",
    )
    second = create_test_beneficiary(
        db,
        user.id,
        account_number="1234567890",
    )

    create_test_rule(db, user.id, first.id, value=400_000, priority=0)
    create_test_rule(db, user.id, second.id, value=200_000, priority=1)

    run = run_split(funding.id, db)

    allocations = db.scalars(
        select(SplitAllocation)
        .where(SplitAllocation.split_run_id == run.id)
        .order_by(SplitAllocation.requested_kobo.desc())
    ).all()

    assert run.allocated_kobo == 400_000
    assert run.remaining_kobo == 100_000
    assert len(allocations) == 2

    skipped = next(item for item in allocations if item.requested_kobo == 200_000)
    successful = next(item for item in allocations if item.requested_kobo == 400_000)

    assert successful.allocated_kobo == 400_000
    assert successful.skip_reason is None
    assert skipped.allocated_kobo == 0
    assert skipped.skip_reason == "insufficient_funds"


def test_run_split_is_idempotent(db: Session):
    user, wallet, funding = create_funded_wallet(db)
    beneficiary = create_test_beneficiary(db, user.id)

    create_test_rule(db, user.id, beneficiary.id, value=300_000)

    first_run = run_split(funding.id, db)
    first_balance = get_account_balance(db, wallet.ledger_account_id)

    second_run = run_split(funding.id, db)
    second_balance = get_account_balance(db, wallet.ledger_account_id)

    runs = db.scalars(select(SplitRun).where(SplitRun.funding_id == funding.id)).all()

    journal_entries = db.scalars(
        select(JournalEntry).where(
            JournalEntry.reference == f"SPLIT_RUN:{funding.payment_reference}"
        )
    ).all()

    assert first_run.id == second_run.id
    assert first_balance == second_balance == 700_000
    assert len(runs) == 1
    assert len(journal_entries) == 1


def test_run_split_rejects_unpaid_funding(db: Session):
    _, _, funding = create_funded_wallet(
        db,
        funding_status="PENDING",
    )

    with pytest.raises(ValueError, match="Funding must be PAID"):
        run_split(funding.id, db)

    assert db.scalars(select(SplitRun)).all() == []


def test_run_split_rejects_disabled_beneficiary(db: Session):
    user, _, funding = create_funded_wallet(db)

    beneficiary = create_test_beneficiary(
        db,
        user.id,
        status="DISABLED",
    )

    create_test_rule(db, user.id, beneficiary.id, value=300_000)

    with pytest.raises(ValueError, match="is not active"):
        run_split(funding.id, db)

    assert db.scalars(select(SplitRun)).all() == []
    assert (
        db.scalars(
            select(JournalEntry).where(
                JournalEntry.reference == f"SPLIT_RUN:{funding.payment_reference}"
            )
        ).all()
        == []
    )


def test_run_split_without_active_rules_creates_no_journal_entry(db: Session):
    _, wallet, funding = create_funded_wallet(db)

    run = run_split(funding.id, db)

    assert run.allocated_kobo == 0
    assert run.remaining_kobo == funding.amount_kobo
    assert run.journal_entry_id is None

    assert get_account_balance(db, wallet.ledger_account_id) == funding.amount_kobo
    assert db.scalars(select(SplitAllocation)).all() == []


def test_run_split_rejects_missing_funding(db: Session):
    with pytest.raises(ValueError, match="Funding record not found"):
        run_split(uuid4(), db)

    assert db.scalars(select(SplitRun)).all() == []
