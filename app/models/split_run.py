from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class SplitRun(Base):
    __tablename__ = "split_runs"
    __table_args__ = (
        CheckConstraint(
            "amount_kobo > 0",
            name="ck_split_runs_amount_positive",
        ),
        CheckConstraint(
            "allocated_kobo >= 0 AND allocated_kobo <= amount_kobo",
            name="ck_split_runs_allocated_amount",
        ),
        CheckConstraint(
            "remaining_kobo >= 0 AND allocated_kobo + remaining_kobo = amount_kobo",
            name="ck_split_runs_remaining_amount",
        ),
        CheckConstraint(
            "status IN ('COMPLETED')",
            name="ck_split_runs_status",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    funding_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("wallet_fundings.id"),
        unique=True,
        nullable=False,
    )
    wallet_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("wallets.id"),
        nullable=False,
    )
    amount_kobo: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )
    allocated_kobo: Mapped[int] = mapped_column(
        BigInteger,
        default=0,
        nullable=False,
    )
    remaining_kobo: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )
    journal_entry_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("journal_entries.id"),
        unique=True,
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(10),
        default="COMPLETED",
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )


class SplitAllocation(Base):
    __tablename__ = "split_allocations"
    __table_args__ = (
        UniqueConstraint(
            "split_run_id",
            "split_rule_id",
            name="uq_split_allocations_run_rule",
        ),
        CheckConstraint(
            "requested_kobo >= 0",
            name="ck_split_allocations_requested_positive",
        ),
        CheckConstraint(
            "allocated_kobo >= 0",
            name="ck_split_allocations_allocated_positive",
        ),
        CheckConstraint(
            "allocated_kobo <= requested_kobo",
            name="ck_split_allocations_allocated_lte_requested",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    split_run_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("split_runs.id"),
        nullable=False,
        index=True,
    )
    split_rule_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("split_rules.id", ondelete="SET NULL"),
        nullable=True,
    )
    beneficiary_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("beneficiaries.id"),
        nullable=False,
    )
    account_name: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )
    account_number: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
    )
    bank_code: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
    )
    bank_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )
    requested_kobo: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )
    allocated_kobo: Mapped[int] = mapped_column(
        BigInteger,
        default=0,
        nullable=False,
    )
    skip_reason: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )
