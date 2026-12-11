from typing import Literal, TypedDict
from uuid import UUID

from sqlalchemy import case, func, select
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


def reconcile_ledger(db: Session) -> dict:
    debit_total = func.coalesce(
        func.sum(
            case(
                (LedgerPosting.entry_type == "DEBIT", LedgerPosting.amount_kobo),
                else_=0,
            )
        ),
        0,
    )

    credit_total = func.coalesce(
        func.sum(
            case(
                (LedgerPosting.entry_type == "CREDIT", LedgerPosting.amount_kobo),
                else_=0,
            )
        ),
        0,
    )

    posting_count = func.count(LedgerPosting.id)

    statement = (
        select(
            JournalEntry.id,
            JournalEntry.reference,
            debit_total.label("debit_total"),
            credit_total.label("credit_total"),
            posting_count.label("posting_count"),
        )
        .outerjoin(
            LedgerPosting,
            LedgerPosting.journal_entry_id == JournalEntry.id,
        )
        .group_by(JournalEntry.id, JournalEntry.reference)
        .order_by(JournalEntry.created_at, JournalEntry.reference)
    )

    rows = db.execute(statement).all()

    discrepancies = [
        {
            "journal_entry_id": str(row.id),
            "reference": row.reference,
            "debit_total_kobo": int(row.debit_total),
            "credit_total_kobo": int(row.credit_total),
            "posting_count": int(row.posting_count),
            "reason": (
                "insufficient_postings" if row.posting_count < 2 else "unbalanced"
            ),
        }
        for row in rows
        if row.posting_count < 2 or row.debit_total != row.credit_total
    ]

    return {
        "total_entries": len(rows),
        "balanced_entries": len(rows) - len(discrepancies),
        "discrepancy_count": len(discrepancies),
        "discrepancies": discrepancies,
    }
