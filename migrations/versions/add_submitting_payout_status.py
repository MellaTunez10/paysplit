"""add submitting payout status

Revision ID: a7c91e42d650
Revises: 1fb48ff91a72
Create Date: 2026-12-10
"""

from collections.abc import Sequence

from alembic import op

revision: str = "a7c91e42d650"
down_revision: str | Sequence[str] | None = "1fb48ff91a72"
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
        "'SUBMITTING', "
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
