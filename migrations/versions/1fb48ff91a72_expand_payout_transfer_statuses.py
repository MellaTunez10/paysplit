"""expand payout transfer statuses

Revision ID: 1fb48ff91a72
Revises: 57f1469528bb
Create Date: 2026-12-10 20:48:02.461667
"""

from collections.abc import Sequence

from alembic import op

revision: str = "1fb48ff91a72"
down_revision: str | Sequence[str] | None = "57f1469528bb"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_payout_transfers_status",
        "payout_transfers",
        type_="check",
    )
    op.create_check_constraint(
        "ck_payout_transfers_status",
        "payout_transfers",
        "status IN ("
        "'PENDING', "
        "'AWAITING_PROCESSING', "
        "'PENDING_AUTHORIZATION', "
        "'OTP_EMAIL_DISPATCH_FAILED', "
        "'IN_PROGRESS', "
        "'SUCCESS', "
        "'FAILED', "
        "'REVERSED', "
        "'EXPIRED'"
        ")",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_payout_transfers_status",
        "payout_transfers",
        type_="check",
    )
    op.create_check_constraint(
        "ck_payout_transfers_status",
        "payout_transfers",
        "status IN ("
        "'PENDING', "
        "'PENDING_AUTHORIZATION', "
        "'IN_PROGRESS', "
        "'SUCCESS', "
        "'FAILED', "
        "'REVERSED', "
        "'EXPIRED'"
        ")",
    )
