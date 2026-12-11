from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class PayoutTransfer(Base):
    __tablename__ = "payout_transfers"
    __table_args__ = (
        UniqueConstraint(
            "allocation_id",
            "attempt_number",
            name="uq_payout_transfers_allocation_attempt",
        ),
        CheckConstraint(
            "attempt_number > 0",
            name="ck_payout_transfers_attempt_positive",
        ),
        CheckConstraint(
            "amount_kobo > 0",
            name="ck_payout_transfers_amount_positive",
        ),
        CheckConstraint(
            "status IN ("
            "'PENDING', "
            "'SUBMITTING', "
            "'AWAITING_PROCESSING', "
            "'PENDING_AUTHORIZATION', "
            "'AUTHORIZING', "
            "'OTP_EMAIL_DISPATCH_FAILED', "
            "'IN_PROGRESS', "
            "'SUCCESS', "
            "'FAILED', "
            "'REVERSED', "
            "'EXPIRED'"
            ")",
            name="ck_payout_transfers_status",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    allocation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("split_allocations.id"),
        nullable=False,
        index=True,
    )
    attempt_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    provider_reference: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
    )
    provider_transaction_reference: Mapped[str | None] = mapped_column(
        String(150),
        unique=True,
        nullable=True,
    )
    amount_kobo: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(30),
        default="PENDING",
        nullable=False,
    )
    failure_reason: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
