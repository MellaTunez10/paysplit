from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

import app.models  # noqa: F401
from app.models.audit_log import AuditLog
from app.models.journal_entry import JournalEntry
from app.models.ledger import LedgerAccount
from app.models.ledger_posting import LedgerPosting
from app.models.notification import Notification
from app.models.user import User
from app.services.audit import record_audit_event
from app.services.notifications import (
    create_notification,
    get_user_notifications,
    mark_notification_as_read,
)


@pytest.fixture
def postgres_session():
    import os

    database_url = os.getenv("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("TEST_DATABASE_URL is not configured")

    url = make_url(database_url)

    if (
        url.database != "paysplit_test"
        or url.host not in {"127.0.0.1", "localhost"}
        or url.port != 5433
    ):
        pytest.fail(
            "Integration tests require the local paysplit_test database on port 5433."
        )

    engine = create_engine(database_url, pool_pre_ping=True)
    session_factory = sessionmaker(
        bind=engine,
        class_=Session,
        autoflush=False,
        expire_on_commit=False,
    )

    db = session_factory()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


def create_test_user(db: Session) -> User:
    user_id = uuid4()
    user = User(
        id=user_id,
        email=f"{user_id}@integration.test",
        full_name="Integration Test User",
        phone_number=f"+234{user_id.int % 10**10:010d}",
    )
    db.add(user)
    db.commit()
    return user


def test_notification_and_audit_persist_in_postgres(postgres_session):
    db = postgres_session
    user = create_test_user(db)

    notification_id = None
    audit_id = None

    try:
        notification = create_notification(
            user_id=user.id,
            title="Integration test",
            message="Notification persisted in PostgreSQL.",
            db=db,
        )
        audit = record_audit_event(
            db=db,
            action="INTEGRATION_TEST",
            actor_user_id=user.id,
            entity_type="notification",
            entity_id=str(notification.id),
            details={"source": "postgres_integration_test"},
        )

        db.commit()
        notification_id = notification.id
        audit_id = audit.id

        db.expire_all()

        stored_notification = db.get(Notification, notification_id)
        stored_audit = db.get(AuditLog, audit_id)

        assert stored_notification is not None
        assert stored_notification.title == "Integration test"
        assert stored_notification.is_read is False

        assert stored_audit is not None
        assert stored_audit.action == "INTEGRATION_TEST"
        assert stored_audit.details["source"] == "postgres_integration_test"

        notifications = get_user_notifications(user.id, db)
        assert any(item.id == notification_id for item in notifications)

        updated = mark_notification_as_read(
            notification_id=notification_id,
            user_id=user.id,
            db=db,
        )
        assert updated.is_read is True

        db.expire_all()
        assert db.get(Notification, notification_id).is_read is True

    finally:
        if audit_id is not None:
            db.query(AuditLog).filter(AuditLog.id == audit_id).delete()
        db.query(Notification).filter(Notification.user_id == user.id).delete()
        db.delete(user)
        db.commit()


def test_balanced_ledger_journal_persists_in_postgres(postgres_session):
    db = postgres_session

    account_suffix = uuid4().hex
    debit_account = LedgerAccount(
        code=f"IT-DEBIT-{account_suffix}",
        name="Integration Test Debit Account",
        account_type="ASSET",
    )
    credit_account = LedgerAccount(
        code=f"IT-CREDIT-{account_suffix}",
        name="Integration Test Credit Account",
        account_type="LIABILITY",
    )
    journal = JournalEntry(
        reference=f"IT-JOURNAL-{account_suffix}",
        description="Balanced integration test journal",
    )

    try:
        db.add_all([debit_account, credit_account, journal])
        db.flush()

        db.add_all(
            [
                LedgerPosting(
                    journal_entry_id=journal.id,
                    account_id=debit_account.id,
                    entry_type="DEBIT",
                    amount_kobo=25000,
                ),
                LedgerPosting(
                    journal_entry_id=journal.id,
                    account_id=credit_account.id,
                    entry_type="CREDIT",
                    amount_kobo=25000,
                ),
            ]
        )
        db.commit()

        journal_id = journal.id
        db.expire_all()

        postings = list(
            db.scalars(
                select(LedgerPosting).where(
                    LedgerPosting.journal_entry_id == journal_id
                )
            ).all()
        )

        assert len(postings) == 2
        assert (
            sum(
                posting.amount_kobo
                for posting in postings
                if posting.entry_type == "DEBIT"
            )
            == 25000
        )
        assert (
            sum(
                posting.amount_kobo
                for posting in postings
                if posting.entry_type == "CREDIT"
            )
            == 25000
        )

    finally:
        if journal.id is not None:
            db.query(LedgerPosting).filter(
                LedgerPosting.journal_entry_id == journal.id
            ).delete()
            db.query(JournalEntry).filter(JournalEntry.id == journal.id).delete()

        for account in (debit_account, credit_account):
            if account.id is not None:
                db.query(LedgerAccount).filter(LedgerAccount.id == account.id).delete()

        db.commit()


def test_concurrent_run_now_submits_one_payout(postgres_session, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event, Lock
    from uuid import uuid4

    from sqlalchemy import delete, select
    from sqlalchemy.orm import sessionmaker

    from app.models.beneficiary import Beneficiary
    from app.models.journal_entry import JournalEntry
    from app.models.ledger import LedgerAccount
    from app.models.ledger_posting import LedgerPosting
    from app.models.payout_transfer import PayoutTransfer
    from app.models.split_run import SplitAllocation, SplitRun
    from app.models.user import User
    from app.models.wallet import Wallet
    from app.models.wallet_funding import WalletFunding
    from app.services.payout import run_now
    from tests.test_payout import create_test_allocation

    db = postgres_session
    session_factory = sessionmaker(
        bind=db.get_bind(),
        class_=Session,
        expire_on_commit=False,
    )

    allocation = create_test_allocation(db)
    allocation_id = allocation.id
    split_run_id = allocation.split_run_id
    beneficiary_id = allocation.beneficiary_id

    split_run = db.get(SplitRun, split_run_id)
    funding = db.get(WalletFunding, split_run.funding_id)
    wallet = db.get(Wallet, split_run.wallet_id)
    user_id = wallet.user_id
    funding_reference = funding.payment_reference
    split_reference = f"TEST_SPLIT:{split_run_id}"

    provider_started = Event()
    release_provider = Event()
    call_lock = Lock()
    provider_calls = []

    def mock_initiate_transfer(**kwargs):
        with call_lock:
            provider_calls.append(kwargs["reference"])

        provider_started.set()
        if not release_provider.wait(timeout=15):
            raise TimeoutError("Provider call was not released")

        return {
            "reference": kwargs["reference"],
            "transactionReference": f"IT-TXN-{uuid4().hex}",
            "status": "IN_PROGRESS",
        }

    monkeypatch.setattr(
        "app.services.payout.monnify.initiate_transfer",
        mock_initiate_transfer,
    )

    def execute_run_now():
        with session_factory() as session:
            return run_now(split_run_id, session)

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(execute_run_now)

            assert provider_started.wait(timeout=10), (
                "First request did not reach the provider"
            )

            second = executor.submit(execute_run_now)
            second_transfers, second_skipped = second.result(timeout=10)

            assert len(second_transfers) == 1
            assert second_skipped == 0
            assert second_transfers[0].status == "SUBMITTING"

            with call_lock:
                assert len(provider_calls) == 1

            release_provider.set()
            first_transfers, first_skipped = first.result(timeout=10)

        assert len(first_transfers) == 1
        assert first_skipped == 0
        assert first_transfers[0].status == "IN_PROGRESS"
        assert first_transfers[0].id == second_transfers[0].id

        with call_lock:
            assert len(provider_calls) == 1

        db.expire_all()
        stored_transfers = db.scalars(
            select(PayoutTransfer).where(PayoutTransfer.allocation_id == allocation_id)
        ).all()

        assert len(stored_transfers) == 1
        assert stored_transfers[0].status == "IN_PROGRESS"

    finally:
        release_provider.set()
        db.rollback()

        references = [
            f"FUNDING:{funding_reference}",
            split_reference,
        ]
        journal_ids = select(JournalEntry.id).where(
            JournalEntry.reference.in_(references)
        )

        db.execute(
            delete(PayoutTransfer).where(PayoutTransfer.allocation_id == allocation_id)
        )
        db.execute(
            delete(LedgerPosting).where(LedgerPosting.journal_entry_id.in_(journal_ids))
        )
        db.execute(delete(JournalEntry).where(JournalEntry.reference.in_(references)))
        db.execute(delete(SplitAllocation).where(SplitAllocation.id == allocation_id))
        db.execute(delete(SplitRun).where(SplitRun.id == split_run_id))
        db.execute(delete(Beneficiary).where(Beneficiary.id == beneficiary_id))
        db.execute(
            delete(WalletFunding).where(
                WalletFunding.payment_reference == funding_reference
            )
        )
        db.execute(delete(Wallet).where(Wallet.id == wallet.id))
        db.execute(
            delete(LedgerAccount).where(
                LedgerAccount.code.in_(
                    [
                        f"WALLET_{user_id.hex}",
                        f"CLEARING_{user_id.hex}",
                    ]
                )
            )
        )
        db.execute(delete(User).where(User.id == user_id))
        db.commit()


def test_concurrent_otp_authorization_calls_provider_once(
    postgres_session,
    monkeypatch,
):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event, Lock
    from uuid import uuid4

    from sqlalchemy import delete, select
    from sqlalchemy.orm import sessionmaker

    from app.models.beneficiary import Beneficiary
    from app.models.journal_entry import JournalEntry
    from app.models.ledger import LedgerAccount
    from app.models.ledger_posting import LedgerPosting
    from app.models.payout_transfer import PayoutTransfer
    from app.models.split_run import SplitAllocation, SplitRun
    from app.models.user import User
    from app.models.wallet import Wallet
    from app.models.wallet_funding import WalletFunding
    from app.services.payout import (
        authorize_payout_transfer,
        create_transfer_attempt,
    )
    from tests.test_payout import create_test_allocation

    db = postgres_session
    session_factory = sessionmaker(
        bind=db.get_bind(),
        class_=Session,
        expire_on_commit=False,
    )

    allocation = create_test_allocation(db)
    allocation_id = allocation.id
    split_run_id = allocation.split_run_id
    beneficiary_id = allocation.beneficiary_id

    transfer = create_transfer_attempt(allocation_id, db)
    transfer.status = "PENDING_AUTHORIZATION"
    db.commit()

    transfer_id = transfer.id
    provider_reference = transfer.provider_reference

    split_run = db.get(SplitRun, split_run_id)
    funding = db.get(WalletFunding, split_run.funding_id)
    wallet = db.get(Wallet, split_run.wallet_id)
    user_id = wallet.user_id
    funding_reference = funding.payment_reference
    split_reference = f"TEST_SPLIT:{split_run_id}"

    provider_started = Event()
    release_provider = Event()
    call_lock = Lock()
    provider_calls = []

    def mock_authorize_transfer(**kwargs):
        with call_lock:
            provider_calls.append(kwargs["reference"])

        provider_started.set()

        if not release_provider.wait(timeout=15):
            raise TimeoutError("Test did not release provider call")

        return {
            "reference": kwargs["reference"],
            "transactionReference": f"IT-AUTH-{uuid4().hex}",
            "status": "IN_PROGRESS",
        }

    monkeypatch.setattr(
        "app.services.payout.monnify.authorize_transfer",
        mock_authorize_transfer,
    )

    def execute_authorization():
        with session_factory() as session:
            return authorize_payout_transfer(
                transfer_id,
                "123456",
                session,
            )

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(execute_authorization)

            assert provider_started.wait(timeout=10), (
                "First authorization did not reach the provider"
            )

            second = executor.submit(execute_authorization)

            with pytest.raises(
                ValueError,
                match="not awaiting authorization",
            ):
                second.result(timeout=10)

            with call_lock:
                assert len(provider_calls) == 1

            release_provider.set()
            first_result = first.result(timeout=10)

        assert first_result.status == "IN_PROGRESS"
        assert first_result.provider_transaction_reference is not None

        with call_lock:
            assert provider_calls == [provider_reference]

        db.expire_all()
        stored_transfer = db.get(PayoutTransfer, transfer_id)

        assert stored_transfer.status == "IN_PROGRESS"
        assert stored_transfer.provider_transaction_reference is not None

        transfer_count = db.scalar(
            select(PayoutTransfer.id).where(
                PayoutTransfer.allocation_id == allocation_id
            )
        )
        assert transfer_count == transfer_id

    finally:
        release_provider.set()
        db.rollback()

        references = [
            f"FUNDING:{funding_reference}",
            split_reference,
        ]
        journal_ids = select(JournalEntry.id).where(
            JournalEntry.reference.in_(references)
        )

        db.execute(
            delete(PayoutTransfer).where(PayoutTransfer.allocation_id == allocation_id)
        )
        db.execute(
            delete(LedgerPosting).where(LedgerPosting.journal_entry_id.in_(journal_ids))
        )
        db.execute(delete(JournalEntry).where(JournalEntry.reference.in_(references)))
        db.execute(delete(SplitAllocation).where(SplitAllocation.id == allocation_id))
        db.execute(delete(SplitRun).where(SplitRun.id == split_run_id))
        db.execute(delete(Beneficiary).where(Beneficiary.id == beneficiary_id))
        db.execute(
            delete(WalletFunding).where(
                WalletFunding.payment_reference == funding_reference
            )
        )
        db.execute(delete(Wallet).where(Wallet.id == wallet.id))
        db.execute(
            delete(LedgerAccount).where(
                LedgerAccount.code.in_(
                    [
                        f"WALLET_{user_id.hex}",
                        f"CLEARING_{user_id.hex}",
                    ]
                )
            )
        )
        db.execute(delete(User).where(User.id == user_id))
        db.commit()


def test_user_cannot_access_another_users_payout_resources(
    postgres_session,
    monkeypatch,
):
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from fastapi import HTTPException
    from sqlalchemy import delete

    from app.api.routes import payouts, receipts
    from app.models.beneficiary import Beneficiary
    from app.models.payout_transfer import PayoutTransfer
    from app.models.split_run import SplitAllocation, SplitRun
    from app.models.wallet import Wallet
    from app.models.wallet_funding import WalletFunding
    from app.schemas.payout import PayoutAuthorizationRequest
    from app.services.payout import create_transfer_attempt
    from tests.test_payout import create_test_allocation

    db = postgres_session
    allocation = create_test_allocation(db)
    split_run = db.get(SplitRun, allocation.split_run_id)
    wallet = db.get(Wallet, split_run.wallet_id)
    owner = db.get(User, wallet.user_id)

    other_user = create_test_user(db)
    transfer = create_transfer_attempt(allocation.id, db)

    transfer.status = "SUCCESS"
    transfer.completed_at = datetime.now(UTC)
    db.commit()

    def provider_must_not_be_called(**kwargs):
        pytest.fail("An unowned payout must not reach the provider.")

    monkeypatch.setattr(
        payouts,
        "reconcile_transfer_status",
        provider_must_not_be_called,
    )
    monkeypatch.setattr(
        payouts,
        "authorize_payout_transfer",
        provider_must_not_be_called,
    )
    monkeypatch.setattr(
        payouts,
        "run_now",
        provider_must_not_be_called,
    )

    try:
        with pytest.raises(HTTPException) as reconcile_error:
            payouts.reconcile_payout(
                transfer.id,
                SimpleNamespace(id=other_user.id),
                db,
            )

        assert reconcile_error.value.status_code == 404

        with pytest.raises(HTTPException) as authorize_error:
            payouts.authorize_payout(
                transfer.id,
                PayoutAuthorizationRequest(authorization_code="123456"),
                SimpleNamespace(id=other_user.id),
                db,
            )

        assert authorize_error.value.status_code == 404

        with pytest.raises(HTTPException) as split_error:
            payouts.run_split_payouts(
                split_run.id,
                SimpleNamespace(id=other_user.id),
                db,
            )

        assert split_error.value.status_code == 404

        with pytest.raises(HTTPException) as receipt_error:
            receipts.retrieve_payout_receipt(
                transfer.id,
                SimpleNamespace(id=other_user.id),
                db,
            )

        assert receipt_error.value.status_code == 404

        # Confirm the legitimate owner can still retrieve the payout receipt.
        receipt = receipts.retrieve_payout_receipt(
            transfer.id,
            SimpleNamespace(id=owner.id),
            db,
        )
        assert receipt["transaction_id"] == transfer.id

    finally:
        db.rollback()

        journal_references = [
            f"FUNDING:{
                db.scalar(
                    select(WalletFunding.payment_reference).where(
                        WalletFunding.wallet_id == wallet.id
                    )
                )
            }",
            f"TEST_SPLIT:{split_run.id}",
        ]

        journal_ids = select(JournalEntry.id).where(
            JournalEntry.reference.in_(journal_references)
        )

        db.execute(
            delete(LedgerPosting).where(LedgerPosting.journal_entry_id.in_(journal_ids))
        )
        db.execute(
            delete(JournalEntry).where(JournalEntry.reference.in_(journal_references))
        )
        db.execute(
            delete(PayoutTransfer).where(PayoutTransfer.allocation_id == allocation.id)
        )
        db.execute(delete(SplitAllocation).where(SplitAllocation.id == allocation.id))
        db.execute(delete(SplitRun).where(SplitRun.id == split_run.id))
        db.execute(
            delete(Beneficiary).where(Beneficiary.id == allocation.beneficiary_id)
        )
        db.execute(delete(WalletFunding).where(WalletFunding.wallet_id == wallet.id))
        db.execute(delete(Wallet).where(Wallet.id == wallet.id))
        db.execute(
            delete(LedgerAccount).where(
                LedgerAccount.code.in_(
                    [
                        f"WALLET_{owner.id.hex}",
                        f"CLEARING_{owner.id.hex}",
                    ]
                )
            )
        )
        db.execute(delete(User).where(User.id.in_([owner.id, other_user.id])))
        db.commit()


def test_concurrent_funding_webhooks_post_one_ledger_entry(
    postgres_session,
    monkeypatch,
):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier, Lock

    from sqlalchemy import delete
    from sqlalchemy.orm import sessionmaker

    from app.models.wallet import Wallet
    from app.models.wallet_funding import WalletFunding
    from app.services.funding import process_funding_webhook
    from app.services.ledger import get_account_balance
    from app.services.wallet import create_wallet

    db = postgres_session
    session_factory = sessionmaker(
        bind=db.get_bind(),
        class_=Session,
        expire_on_commit=False,
    )

    user = create_test_user(db)
    user_id = user.id
    wallet = create_wallet(user_id, db)
    wallet_id = wallet.id
    funding_reference = f"PSF-IT-{uuid4().hex.upper()}"
    transaction_reference = f"IT-FUNDING-{uuid4().hex.upper()}"
    amount_kobo = 500_000

    funding = WalletFunding(
        wallet_id=wallet_id,
        payment_reference=funding_reference,
        transaction_reference=transaction_reference,
        amount_kobo=amount_kobo,
        currency="NGN",
        status="PENDING",
    )
    db.add(funding)
    db.commit()
    funding_id = funding.id

    provider_barrier = Barrier(2)
    call_lock = Lock()
    provider_calls = []

    def mock_verify_transaction(payment_reference):
        with call_lock:
            provider_calls.append(payment_reference)

        provider_barrier.wait(timeout=15)

        return {
            "transactionReference": transaction_reference,
            "paymentReference": payment_reference,
            "paymentStatus": "PAID",
            "amountPaid": "5000.00",
            "currency": "NGN",
        }

    monkeypatch.setattr(
        "app.services.funding.monnify.verify_transaction",
        mock_verify_transaction,
    )

    def execute_webhook():
        with session_factory() as session:
            result = process_funding_webhook(funding_reference, session)
            return result.id, result.status

    journal_reference = f"WALLET_FUNDING:{funding_reference}"

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(execute_webhook)
            second = executor.submit(execute_webhook)

            first_result = first.result(timeout=30)
            second_result = second.result(timeout=30)

        assert first_result == (funding_id, "PAID")
        assert second_result == (funding_id, "PAID")

        assert len(provider_calls) == 2
        assert provider_calls == [funding_reference, funding_reference]

        db.expire_all()

        stored_funding = db.get(WalletFunding, funding_id)
        assert stored_funding is not None
        assert stored_funding.status == "PAID"
        assert stored_funding.transaction_reference == transaction_reference
        assert stored_funding.paid_at is not None

        journals = db.scalars(
            select(JournalEntry).where(JournalEntry.reference == journal_reference)
        ).all()
        assert len(journals) == 1

        postings = db.scalars(
            select(LedgerPosting).where(
                LedgerPosting.journal_entry_id == journals[0].id
            )
        ).all()

        assert len(postings) == 2
        assert (
            sum(
                posting.amount_kobo
                for posting in postings
                if posting.entry_type == "DEBIT"
            )
            == amount_kobo
        )
        assert (
            sum(
                posting.amount_kobo
                for posting in postings
                if posting.entry_type == "CREDIT"
            )
            == amount_kobo
        )

        stored_wallet = db.get(Wallet, wallet_id)
        assert stored_wallet is not None
        assert get_account_balance(db, stored_wallet.ledger_account_id) == amount_kobo

    finally:
        db.rollback()

        journal_ids = select(JournalEntry.id).where(
            JournalEntry.reference == journal_reference
        )

        db.execute(
            delete(LedgerPosting).where(LedgerPosting.journal_entry_id.in_(journal_ids))
        )
        db.execute(
            delete(JournalEntry).where(JournalEntry.reference == journal_reference)
        )
        db.execute(delete(WalletFunding).where(WalletFunding.id == funding_id))
        db.execute(delete(Wallet).where(Wallet.id == wallet_id))
        db.execute(
            delete(LedgerAccount).where(LedgerAccount.code == f"WALLET_{user_id.hex}")
        )
        db.execute(delete(User).where(User.id == user_id))
        db.commit()
