"""add ledger posting constraints

Revision ID: f56ae7776168
Revises: 57b8cbffabe9
Create Date: 2026-12-09 21:51:44.818783

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f56ae7776168"
down_revision: str | Sequence[str] | None = "57b8cbffabe9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_check_constraint(
        "ck_ledger_postings_amount_positive",
        "ledger_postings",
        "amount_kobo > 0",
    )

    op.create_check_constraint(
        "ck_ledger_postings_entry_type",
        "ledger_postings",
        "entry_type IN ('DEBIT', 'CREDIT')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_ledger_postings_entry_type",
        "ledger_postings",
        type_="check",
    )

    op.drop_constraint(
        "ck_ledger_postings_amount_positive",
        "ledger_postings",
        type_="check",
    )
