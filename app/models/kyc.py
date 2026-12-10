from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class KYCVerification(Base):
    __tablename__ = "kyc_verifications"
    __table_args__ = (
        CheckConstraint(
            "method IN ('bvn', 'nin')",
            name="ck_kyc_verifications_method",
        ),
        CheckConstraint(
            "status IN ('pending', 'failed', 'verified')",
            name="ck_kyc_verifications_status",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id"),
        unique=True,
        nullable=False,
    )
    method: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20),
        default="pending",
        nullable=False,
    )
    provider_ref: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )
    id_last4: Mapped[str | None] = mapped_column(
        String(4),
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
