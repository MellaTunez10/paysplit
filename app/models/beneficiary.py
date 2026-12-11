from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Beneficiary(Base):
    __tablename__ = "beneficiaries"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "account_number",
            "bank_code",
            name="uq_beneficiaries_user_account_bank",
        ),
        CheckConstraint(
            "length(account_number) = 10",
            name="ck_beneficiaries_account_number_length",
        ),
        CheckConstraint(
            "length(bank_code) > 0",
            name="ck_beneficiaries_bank_code_not_empty",
        ),
        CheckConstraint(
            "status IN ('ACTIVE', 'DISABLED')",
            name="ck_beneficiaries_status",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
        index=True,
    )
    account_number: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
    )
    account_name: Mapped[str] = mapped_column(
        String(150),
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
    status: Mapped[str] = mapped_column(
        String(10),
        default="ACTIVE",
        nullable=False,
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
