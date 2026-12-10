from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class LedgerPosting(Base):
    __tablename__ = "ledger_postings"

    __table_args__ = (
        CheckConstraint(
            "amount_kobo > 0",
            name="ck_ledger_postings_amount_positive",
        ),
        CheckConstraint(
            "entry_type IN ('DEBIT', 'CREDIT')",
            name="ck_ledger_postings_entry_type",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid4,
    )
    journal_entry_id: Mapped[UUID] = mapped_column(
        ForeignKey("journal_entries.id"),
        nullable=False,
    )
    account_id: Mapped[UUID] = mapped_column(
        ForeignKey("ledger_accounts.id"),
        nullable=False,
    )
    entry_type: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
    )
    amount_kobo: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )
