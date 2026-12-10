"""add kyc method and status constraints

Revision ID: 62b9b06a4cbf
Revises: 0b0b14e64cd8
Create Date: 2026-12-10 06:15:03.708893

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "62b9b06a4cbf"
down_revision: str | Sequence[str] | None = "0b0b14e64cd8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_check_constraint(
        "ck_kyc_verifications_method",
        "kyc_verifications",
        "method IN ('bvn', 'nin')",
    )

    op.create_check_constraint(
        "ck_kyc_verifications_status",
        "kyc_verifications",
        "status IN ('pending', 'failed', 'verified')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_kyc_verifications_status",
        "kyc_verifications",
        type_="check",
    )

    op.drop_constraint(
        "ck_kyc_verifications_method",
        "kyc_verifications",
        type_="check",
    )
