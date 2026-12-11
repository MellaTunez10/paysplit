"""add authorizing payout status

Revision ID: b6d4e2f91c30
Revises: 9ef5d376248d
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b6d4e2f91c30"
down_revision: str | Sequence[str] | None = "9ef5d376248d"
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
        "'AUTHORIZING', "
        "'OTP_EMAIL_DISPATCH_FAILED', "
        "'IN_PROGRESS', "
        "'SUCCESS', "
        "'FAILED', "
        "'REVERSED', "
        "'EXPIRED'"
        ")",
    )


def downgrade() -> None:
    bind = op.get_bind()
    authorizing_count = bind.scalar(
        sa.text("SELECT COUNT(*) FROM payout_transfers WHERE status = 'AUTHORIZING'")
    )

    if authorizing_count:
        raise RuntimeError(
            "Cannot downgrade while payout transfers are AUTHORIZING. "
            "Reconcile them before downgrading."
        )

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
