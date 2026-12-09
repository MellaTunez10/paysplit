"""add ledger account type constraint

Revision ID: 9a84850f5ea8
Revises: f56ae7776168
Create Date: 2026-12-09 22:15:38.514522

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9a84850f5ea8"
down_revision: str | Sequence[str] | None = "f56ae7776168"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_check_constraint(
        "ck_ledger_accounts_account_type",
        "ledger_accounts",
        "account_type IN ('ASSET', 'LIABILITY', 'EQUITY', 'REVENUE', 'EXPENSE')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_ledger_accounts_account_type",
        "ledger_accounts",
        type_="check",
    )
