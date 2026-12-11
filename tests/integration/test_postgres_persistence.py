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
