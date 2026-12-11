from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models.journal_entry import JournalEntry
from app.models.ledger import LedgerAccount
from app.models.ledger_posting import LedgerPosting
from app.models.payout_transfer import PayoutTransfer
from app.models.split_run import SplitAllocation, SplitRun
from app.providers.monnify import MonnifyTimeoutError
from app.services.ledger import get_account_balance, post_entry
from app.services.ledger_accounts import get_or_create_beneficiary_payouts_account
from app.services.payout import (
    apply_transfer_status,
    authorize_payout_transfer,
    create_transfer_attempt,
    process_payout_webhook,
    reconcile_transfer_status,
    run_now,
    submit_transfer,
)
from tests.test_split_runner import (
    create_funded_wallet,
    create_test_beneficiary,
)


@pytest.fixture
def db():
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


def create_test_allocation(db: Session, amount_kobo: int = 300_000):
    user, wallet, funding = create_funded_wallet(db)
    beneficiary = create_test_beneficiary(db, user.id)

    split_run = SplitRun(
        funding_id=funding.id,
        wallet_id=wallet.id,
        amount_kobo=funding.amount_kobo,
        allocated_kobo=amount_kobo,
        remaining_kobo=funding.amount_kobo - amount_kobo,
        status="COMPLETED",
    )
    db.add(split_run)
    db.flush()

    allocation = SplitAllocation(
        split_run_id=split_run.id,
        beneficiary_id=beneficiary.id,
        account_name=beneficiary.account_name,
        account_number=beneficiary.account_number,
        bank_code=beneficiary.bank_code,
        bank_name=beneficiary.bank_name,
        requested_kobo=amount_kobo,
        allocated_kobo=amount_kobo,
    )
    db.add(allocation)
    db.flush()

    if amount_kobo > 0:
        pending_account = get_or_create_beneficiary_payouts_account(db)

        post_entry(
            db,
            reference=f"TEST_SPLIT:{split_run.id}",
            description="Test split allocation",
            postings=[
                {
                    "account_id": wallet.ledger_account_id,
                    "entry_type": "DEBIT",
                    "amount_kobo": amount_kobo,
                },
                {
                    "account_id": pending_account.id,
                    "entry_type": "CREDIT",
                    "amount_kobo": amount_kobo,
                },
            ],
            commit=False,
        )

    db.commit()
    return allocation


def test_create_transfer_attempt(db: Session):
    allocation = create_test_allocation(db)

    transfer = create_transfer_attempt(allocation.id, db)

    assert transfer.allocation_id == allocation.id
    assert transfer.attempt_number == 1
    assert transfer.amount_kobo == 300_000
    assert transfer.status == "PENDING"
    assert transfer.provider_reference.startswith("PSP-")


def test_cannot_create_duplicate_active_attempt(db: Session):
    allocation = create_test_allocation(db)

    first = create_transfer_attempt(allocation.id, db)

    with pytest.raises(ValueError, match="active or successful"):
        create_transfer_attempt(allocation.id, db)

    transfers = db.scalars(
        select(PayoutTransfer).where(PayoutTransfer.allocation_id == allocation.id)
    ).all()

    assert len(transfers) == 1
    assert transfers[0].id == first.id


def test_failed_attempt_can_be_retried(db: Session):
    allocation = create_test_allocation(db)

    first = create_transfer_attempt(allocation.id, db)
    first.status = "FAILED"
    db.commit()

    second = create_transfer_attempt(allocation.id, db)

    assert second.attempt_number == 2
    assert second.provider_reference != first.provider_reference
    assert second.status == "PENDING"


def test_cannot_create_attempt_for_zero_allocation(db: Session):
    allocation = create_test_allocation(db, amount_kobo=0)

    with pytest.raises(ValueError, match="no funds"):
        create_transfer_attempt(allocation.id, db)


def test_normal_attempt_references_are_unique(db: Session):
    first_allocation = create_test_allocation(db)
    second_allocation = create_test_allocation(db)

    first = create_transfer_attempt(first_allocation.id, db)
    second = create_transfer_attempt(second_allocation.id, db)

    assert first.provider_reference != second.provider_reference


@patch("app.services.payout.monnify.initiate_transfer")
def test_submit_transfer_success(mock_initiate, db: Session):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)

    mock_initiate.return_value = {
        "reference": transfer.provider_reference,
        "transactionReference": "MONNIFY-TXN-123",
        "status": "PENDING",
    }

    result = submit_transfer(transfer.id, db)

    assert result.status == "PENDING"
    assert result.provider_transaction_reference == "MONNIFY-TXN-123"

    mock_initiate.assert_called_once_with(
        amount_kobo=300_000,
        reference=transfer.provider_reference,
        narration=f"PaySplit beneficiary payout {transfer.provider_reference}",
        destination_account_number="0123456789",
        destination_account_name="Test Beneficiary",
        destination_bank_code="058",
    )


@patch("app.services.payout.monnify.initiate_transfer")
def test_submit_transfer_normalizes_completed_status(mock_initiate, db: Session):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)

    mock_initiate.return_value = {
        "reference": transfer.provider_reference,
        "status": "COMPLETED",
    }

    result = submit_transfer(transfer.id, db)

    assert result.status == "SUCCESS"


@patch("app.services.payout.monnify.initiate_transfer")
def test_submit_transfer_timeout_keeps_transfer_pending(
    mock_initiate,
    db: Session,
):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)

    mock_initiate.side_effect = MonnifyTimeoutError("Request timed out")

    with pytest.raises(MonnifyTimeoutError):
        submit_transfer(transfer.id, db)

    db.refresh(transfer)
    assert transfer.status == "SUBMITTING"


@patch("app.services.payout.monnify.initiate_transfer")
def test_cannot_submit_transfer_twice(mock_initiate, db: Session):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)

    transfer.status = "IN_PROGRESS"
    db.commit()

    with pytest.raises(ValueError, match="Only PENDING"):
        submit_transfer(transfer.id, db)

    mock_initiate.assert_not_called()


@patch("app.services.payout.monnify.initiate_transfer")
def test_submit_transfer_rejects_unknown_provider_status(
    mock_initiate,
    db: Session,
):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)

    mock_initiate.return_value = {
        "reference": transfer.provider_reference,
        "status": "UNKNOWN_STATUS",
    }

    with pytest.raises(ValueError, match="Unsupported"):
        submit_transfer(transfer.id, db)

    db.refresh(transfer)
    assert transfer.status == "SUBMITTING"


def get_postings(db: Session, reference: str):
    journal = db.scalar(select(JournalEntry).where(JournalEntry.reference == reference))
    if journal is None:
        return []

    return db.scalars(
        select(LedgerPosting).where(LedgerPosting.journal_entry_id == journal.id)
    ).all()


def test_successful_transfer_posts_settlement_once(db: Session):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)

    apply_transfer_status(transfer.id, "SUCCESS", db)

    postings = get_postings(
        db,
        f"PAYOUT_SETTLED:{transfer.provider_reference}",
    )

    assert len(postings) == 2
    assert sum(p.amount_kobo for p in postings) == 600_000
    assert sum(p.amount_kobo for p in postings if p.entry_type == "DEBIT") == 300_000
    assert sum(p.amount_kobo for p in postings if p.entry_type == "CREDIT") == 300_000

    pending = db.scalar(
        select(LedgerAccount).where(LedgerAccount.code == "BENEFICIARY_PAYOUTS_PENDING")
    )
    clearing = db.scalar(
        select(LedgerAccount).where(LedgerAccount.code == "MONNIFY_CLEARING")
    )

    assert pending is not None
    assert clearing is not None
    assert get_account_balance(db, pending.id) == 0
    assert get_account_balance(db, clearing.id) == -300_000


def test_duplicate_success_notification_does_not_duplicate_journal(
    db: Session,
):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)

    apply_transfer_status(transfer.id, "SUCCESS", db)
    apply_transfer_status(transfer.id, "SUCCESS", db)

    journals = db.scalars(
        select(JournalEntry).where(
            JournalEntry.reference == f"PAYOUT_SETTLED:{transfer.provider_reference}"
        )
    ).all()

    assert len(journals) == 1


def test_failed_transfer_does_not_settle_pending_liability(db: Session):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)

    apply_transfer_status(transfer.id, "FAILED", db)

    assert transfer.status == "FAILED"

    assert (
        get_postings(
            db,
            f"PAYOUT_SETTLED:{transfer.provider_reference}",
        )
        == []
    )

    pending = db.scalar(
        select(LedgerAccount).where(LedgerAccount.code == "BENEFICIARY_PAYOUTS_PENDING")
    )

    assert pending is not None
    assert get_account_balance(db, pending.id) == 300_000


def test_reversed_transfer_posts_opposite_entries(db: Session):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)

    apply_transfer_status(transfer.id, "SUCCESS", db)
    apply_transfer_status(transfer.id, "REVERSED", db)

    settlement = get_postings(
        db,
        f"PAYOUT_SETTLED:{transfer.provider_reference}",
    )
    reversal = get_postings(
        db,
        f"PAYOUT_REVERSED:{transfer.provider_reference}",
    )

    assert len(settlement) == 2
    assert len(reversal) == 2

    assert sum(p.amount_kobo for p in reversal) == 600_000
    assert sum(p.amount_kobo for p in reversal if p.entry_type == "DEBIT") == 300_000
    assert sum(p.amount_kobo for p in reversal if p.entry_type == "CREDIT") == 300_000

    pending = db.scalar(
        select(LedgerAccount).where(LedgerAccount.code == "BENEFICIARY_PAYOUTS_PENDING")
    )
    clearing = db.scalar(
        select(LedgerAccount).where(LedgerAccount.code == "MONNIFY_CLEARING")
    )

    assert pending is not None
    assert clearing is not None
    assert get_account_balance(db, pending.id) == 300_000
    assert get_account_balance(db, clearing.id) == 0


def test_cannot_reverse_transfer_before_success(db: Session):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)

    with pytest.raises(ValueError, match="Only a successful"):
        apply_transfer_status(transfer.id, "REVERSED", db)

    db.refresh(transfer)
    assert transfer.status == "PENDING"


def test_cannot_settle_failed_transfer(db: Session):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)

    apply_transfer_status(transfer.id, "FAILED", db)

    with pytest.raises(ValueError, match="Cannot mark transfer successful"):
        apply_transfer_status(transfer.id, "SUCCESS", db)

    db.refresh(transfer)
    assert transfer.status == "FAILED"


@patch("app.services.payout.monnify.get_transfer_status")
def test_reconcile_transfer_success(mock_get_status, db: Session):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)

    mock_get_status.return_value = {
        "reference": transfer.provider_reference,
        "transactionReference": "MONNIFY-TXN-456",
        "status": "SUCCESS",
    }

    result = reconcile_transfer_status(transfer.id, db)

    assert result.status == "SUCCESS"
    assert result.provider_transaction_reference == "MONNIFY-TXN-456"

    assert (
        len(
            get_postings(
                db,
                f"PAYOUT_SETTLED:{transfer.provider_reference}",
            )
        )
        == 2
    )


@patch("app.services.payout.monnify.get_transfer_status")
def test_reconcile_transfer_pending_does_not_settle(
    mock_get_status,
    db: Session,
):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)

    mock_get_status.return_value = {
        "reference": transfer.provider_reference,
        "status": "IN_PROGRESS",
    }

    result = reconcile_transfer_status(transfer.id, db)

    assert result.status == "IN_PROGRESS"
    assert (
        get_postings(
            db,
            f"PAYOUT_SETTLED:{transfer.provider_reference}",
        )
        == []
    )


@patch("app.services.payout.monnify.get_transfer_status")
def test_reconcile_authorizing_transfer_returns_to_pending_authorization(
    mock_get_status,
    db: Session,
):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)
    transfer.status = "AUTHORIZING"
    db.commit()

    mock_get_status.return_value = {
        "reference": transfer.provider_reference,
        "status": "PENDING_AUTHORIZATION",
    }

    result = reconcile_transfer_status(transfer.id, db)

    assert result.status == "PENDING_AUTHORIZATION"
    mock_get_status.assert_called_once_with(transfer.provider_reference)


@patch("app.services.payout.monnify.get_transfer_status")
def test_reconcile_transfer_rejects_mismatched_reference(
    mock_get_status,
    db: Session,
):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)

    mock_get_status.return_value = {
        "reference": "SOME-OTHER-REFERENCE",
        "status": "SUCCESS",
    }

    with pytest.raises(ValueError, match="mismatched"):
        reconcile_transfer_status(transfer.id, db)

    db.refresh(transfer)
    assert transfer.status == "PENDING"


@patch("app.services.payout.monnify.get_transfer_status")
def test_reconcile_transfer_timeout_preserves_pending(
    mock_get_status,
    db: Session,
):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)

    mock_get_status.side_effect = MonnifyTimeoutError("Request timed out")

    with pytest.raises(MonnifyTimeoutError):
        reconcile_transfer_status(transfer.id, db)

    db.refresh(transfer)
    assert transfer.status == "PENDING"


@patch("app.services.payout.monnify.get_transfer_status")
def test_reconcile_terminal_transfer_skips_provider_call(
    mock_get_status,
    db: Session,
):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)

    apply_transfer_status(transfer.id, "FAILED", db)

    result = reconcile_transfer_status(transfer.id, db)

    assert result.status == "FAILED"
    mock_get_status.assert_not_called()


def test_payout_webhook_settles_matching_transfer(db: Session):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)

    result = process_payout_webhook(
        provider_reference=transfer.provider_reference,
        amount="3000.00",
        currency="NGN",
        provider_status="SUCCESS",
        transaction_reference="MONNIFY-TXN-WEBHOOK",
        db=db,
    )

    assert result.status == "SUCCESS"
    assert result.provider_transaction_reference == "MONNIFY-TXN-WEBHOOK"
    assert len(get_postings(db, f"PAYOUT_SETTLED:{transfer.provider_reference}")) == 2


def test_duplicate_payout_webhook_does_not_duplicate_settlement(db: Session):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)

    for _ in range(2):
        process_payout_webhook(
            provider_reference=transfer.provider_reference,
            amount="3000.00",
            currency="NGN",
            provider_status="SUCCESS",
            db=db,
        )

    assert len(get_postings(db, f"PAYOUT_SETTLED:{transfer.provider_reference}")) == 2


def test_payout_webhook_rejects_amount_mismatch(db: Session):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)

    with pytest.raises(ValueError, match="amount does not match"):
        process_payout_webhook(
            provider_reference=transfer.provider_reference,
            amount="2999.00",
            currency="NGN",
            provider_status="SUCCESS",
            db=db,
        )

    db.refresh(transfer)
    assert transfer.status == "PENDING"


def test_payout_webhook_ignores_unknown_transfer(db: Session):
    with pytest.raises(ValueError, match="not found"):
        process_payout_webhook(
            provider_reference="UNKNOWN-REFERENCE",
            amount="3000.00",
            currency="NGN",
            provider_status="SUCCESS",
            db=db,
        )


def test_payout_webhook_rejects_wrong_currency(db: Session):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)

    with pytest.raises(ValueError, match="currency"):
        process_payout_webhook(
            provider_reference=transfer.provider_reference,
            amount="3000.00",
            currency="USD",
            provider_status="SUCCESS",
            db=db,
        )


@patch("app.services.payout.monnify.authorize_transfer")
def test_authorize_payout_transfer_succeeds(mock_authorize, db: Session):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)
    transfer.status = "PENDING_AUTHORIZATION"
    db.commit()

    mock_authorize.return_value = {
        "reference": transfer.provider_reference,
        "transactionReference": "MONNIFY-AUTH-123",
        "status": "IN_PROGRESS",
    }

    result = authorize_payout_transfer(
        transfer.id,
        "123456",
        db,
    )

    mock_authorize.assert_called_once_with(
        reference=transfer.provider_reference,
        authorization_code="123456",
    )
    assert result.status == "IN_PROGRESS"
    assert result.provider_transaction_reference == "MONNIFY-AUTH-123"


def test_authorize_payout_transfer_rejects_missing_transfer(db: Session):
    with pytest.raises(ValueError, match="Payout transfer not found"):
        authorize_payout_transfer(uuid4(), "123456", db)


def test_authorize_payout_transfer_rejects_wrong_status(db: Session):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)

    with pytest.raises(ValueError, match="not awaiting authorization"):
        authorize_payout_transfer(transfer.id, "123456", db)


@patch("app.services.payout.monnify.authorize_transfer")
def test_authorize_payout_transfer_rejects_mismatched_reference(
    mock_authorize,
    db: Session,
):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)
    transfer.status = "PENDING_AUTHORIZATION"
    db.commit()

    mock_authorize.return_value = {
        "reference": "WRONG-REFERENCE",
        "status": "IN_PROGRESS",
    }

    with pytest.raises(ValueError, match="mismatched"):
        authorize_payout_transfer(transfer.id, "123456", db)

    db.refresh(transfer)
    assert transfer.status == "AUTHORIZING"


@patch("app.services.payout.monnify.authorize_transfer")
def test_authorize_payout_transfer_rejects_invalid_transaction_reference(
    mock_authorize,
    db: Session,
):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)
    transfer.status = "PENDING_AUTHORIZATION"
    db.commit()

    mock_authorize.return_value = {
        "reference": transfer.provider_reference,
        "transactionReference": 12345,
        "status": "IN_PROGRESS",
    }

    with pytest.raises(ValueError, match="invalid transaction reference"):
        authorize_payout_transfer(transfer.id, "123456", db)

    db.refresh(transfer)
    assert transfer.status == "AUTHORIZING"


@patch("app.services.payout.monnify.authorize_transfer")
def test_authorize_payout_transfer_timeout_keeps_authorizing(
    mock_authorize,
    db: Session,
):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)
    transfer.status = "PENDING_AUTHORIZATION"
    db.commit()

    mock_authorize.side_effect = MonnifyTimeoutError("Request timed out")

    with pytest.raises(MonnifyTimeoutError):
        authorize_payout_transfer(transfer.id, "123456", db)

    db.refresh(transfer)
    assert transfer.status == "AUTHORIZING"
    mock_authorize.assert_called_once()


@patch("app.services.payout.monnify.authorize_transfer")
def test_authorize_payout_transfer_rejects_duplicate_attempt(
    mock_authorize,
    db: Session,
):
    allocation = create_test_allocation(db)
    transfer = create_transfer_attempt(allocation.id, db)
    transfer.status = "AUTHORIZING"
    db.commit()

    with pytest.raises(ValueError, match="not awaiting authorization"):
        authorize_payout_transfer(transfer.id, "123456", db)

    mock_authorize.assert_not_called()


def test_run_now_creates_and_submits_transfer_once(
    db: Session,
    monkeypatch,
):
    allocation = create_test_allocation(db)
    submitted_ids = []

    def mock_submit(transfer_id, session):
        submitted_ids.append(transfer_id)
        transfer = session.get(PayoutTransfer, transfer_id)
        transfer.status = "IN_PROGRESS"
        session.commit()
        return transfer

    monkeypatch.setattr(
        "app.services.payout.submit_transfer",
        mock_submit,
    )

    first_transfers, first_skipped = run_now(allocation.split_run_id, db)
    second_transfers, second_skipped = run_now(allocation.split_run_id, db)

    assert len(first_transfers) == 1
    assert len(second_transfers) == 1
    assert first_transfers[0].id == second_transfers[0].id
    assert first_transfers[0].status == "IN_PROGRESS"
    assert first_skipped == second_skipped == 0
    assert len(submitted_ids) == 1


def test_run_now_does_not_retry_failed_attempt(
    db: Session,
    monkeypatch,
):
    allocation = create_test_allocation(db)
    existing = create_transfer_attempt(allocation.id, db)
    existing.status = "FAILED"
    db.commit()

    def unexpected_submission(*args, **kwargs):
        pytest.fail("Run Now must not automatically retry failed attempts")

    monkeypatch.setattr(
        "app.services.payout.submit_transfer",
        unexpected_submission,
    )

    transfers, skipped = run_now(allocation.split_run_id, db)

    assert len(transfers) == 1
    assert transfers[0].id == existing.id
    assert transfers[0].status == "FAILED"
    assert skipped == 0


def test_run_now_submits_existing_pending_attempt(
    db: Session,
    monkeypatch,
):
    allocation = create_test_allocation(db)
    existing = create_transfer_attempt(allocation.id, db)
    submitted_ids = []

    def mock_submit(transfer_id, session):
        submitted_ids.append(transfer_id)
        transfer = session.get(PayoutTransfer, transfer_id)
        transfer.status = "IN_PROGRESS"
        session.commit()
        return transfer

    monkeypatch.setattr(
        "app.services.payout.submit_transfer",
        mock_submit,
    )

    transfers, skipped = run_now(allocation.split_run_id, db)

    assert len(transfers) == 1
    assert transfers[0].id == existing.id
    assert transfers[0].status == "IN_PROGRESS"
    assert submitted_ids == [existing.id]
    assert skipped == 0


def test_run_now_skips_zero_allocations(db: Session, monkeypatch):
    allocation = create_test_allocation(db, amount_kobo=0)

    def unexpected_submission(*args, **kwargs):
        pytest.fail("Zero allocations must not be submitted")

    monkeypatch.setattr(
        "app.services.payout.submit_transfer",
        unexpected_submission,
    )

    transfers, skipped = run_now(allocation.split_run_id, db)

    assert transfers == []
    assert skipped == 1


def test_run_now_preserves_uncertain_submission(
    db: Session,
):
    from app.providers.monnify import MonnifyTimeoutError

    allocation = create_test_allocation(db)

    with patch(
        "app.services.payout.monnify.initiate_transfer",
        side_effect=MonnifyTimeoutError("Request timed out"),
    ) as mock_initiate:
        transfers, skipped = run_now(allocation.split_run_id, db)

    assert len(transfers) == 1
    assert transfers[0].status == "SUBMITTING"
    assert skipped == 0
    mock_initiate.assert_called_once()
