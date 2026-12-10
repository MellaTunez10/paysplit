from typing import Literal, TypedDict
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.journal_entry import JournalEntry
from app.models.ledger import LedgerAccount
from app.models.ledger_posting import LedgerPosting


class PostingData(TypedDict):
    account_id: UUID
    entry_type: Literal["DEBIT", "CREDIT"]
    amount_kobo: int


def post_entry(
    db: Session,
    reference: str,
    description: str,
    postings: list[PostingData],
    commit: bool = True,
) -> JournalEntry:
    # 1. Validate the number of postings.
    if len(postings) < 2:
        raise ValueError("A journal entry requires at least two postings")

    # 2. Validate posting amounts and types.
    for posting in postings:
        amount = posting["amount_kobo"]

        if isinstance(amount, bool) or not isinstance(amount, int):
            raise ValueError("Posting amounts must be integers")

        if amount <= 0:
            raise ValueError("Posting amounts must be greater than zero")

        if posting["entry_type"] not in ("DEBIT", "CREDIT"):
            raise ValueError("Entry type must be DEBIT or CREDIT")

    # 3. Calculate debit and credit totals.
    total_debits = sum(p["amount_kobo"] for p in postings if p["entry_type"] == "DEBIT")
    total_credits = sum(
        p["amount_kobo"] for p in postings if p["entry_type"] == "CREDIT"
    )

    if total_debits != total_credits:
        raise ValueError("Total debits must equal total credits")

    try:
        # 4. Validate reference and description.
        if not reference.strip():
            raise ValueError("Reference cannot be empty")

        if not description.strip():
            raise ValueError("Description cannot be empty")

        if db.scalar(
            select(JournalEntry.id).where(JournalEntry.reference == reference)
        ):
            raise ValueError("Journal entry reference already exists")

        # 5. Verify that every referenced ledger account exists.
        account_ids = {posting["account_id"] for posting in postings}

        existing_accounts = set(
            db.scalars(
                select(LedgerAccount.id).where(LedgerAccount.id.in_(account_ids))
            ).all()
        )

        if existing_accounts != account_ids:
            raise ValueError("One or more ledger accounts do not exist")

        # 6. Create the journal entry.
        journal_entry = JournalEntry(
            reference=reference,
            description=description,
        )

        db.add(journal_entry)
        db.flush()

        # 7. Create individual postings.
        for posting in postings:
            db.add(
                LedgerPosting(
                    journal_entry_id=journal_entry.id,
                    account_id=posting["account_id"],
                    entry_type=posting["entry_type"],
                    amount_kobo=posting["amount_kobo"],
                )
            )

        db.flush()

        # 8. Commit only when requested.
        if commit:
            db.commit()
            db.refresh(journal_entry)

        return journal_entry

    except Exception:
        # The caller owns rollback when commit=False.
        if commit:
            db.rollback()
        raise


def get_account_balance(db: Session, account_id: UUID) -> int:
    account = db.get(LedgerAccount, account_id)

    if account is None:
        raise ValueError("Ledger account does not exist")

    valid_account_types = {
        "ASSET",
        "LIABILITY",
        "EQUITY",
        "REVENUE",
        "EXPENSE",
    }

    if account.account_type not in valid_account_types:
        raise ValueError("Invalid ledger account type")

    debit_total = (
        db.scalar(
            select(
                func.coalesce(
                    func.sum(LedgerPosting.amount_kobo),
                    0,
                )
            ).where(
                LedgerPosting.account_id == account_id,
                LedgerPosting.entry_type == "DEBIT",
            )
        )
        or 0
    )

    credit_total = (
        db.scalar(
            select(
                func.coalesce(
                    func.sum(LedgerPosting.amount_kobo),
                    0,
                )
            ).where(
                LedgerPosting.account_id == account_id,
                LedgerPosting.entry_type == "CREDIT",
            )
        )
        or 0
    )

    if account.account_type in ("ASSET", "EXPENSE"):
        return int(debit_total - credit_total)

    return int(credit_total - debit_total)
