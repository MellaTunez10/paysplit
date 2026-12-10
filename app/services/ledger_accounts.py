from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.ledger import LedgerAccount


def get_or_create_monnify_clearing_account(db: Session) -> LedgerAccount:
    account = db.scalar(
        select(LedgerAccount).where(LedgerAccount.code == "MONNIFY_CLEARING")
    )

    if account is not None:
        if account.account_type != "ASSET":
            raise ValueError("MONNIFY_CLEARING must be an ASSET account")
        return account

    account = LedgerAccount(
        code="MONNIFY_CLEARING",
        name="Monnify Clearing Account",
        account_type="ASSET",
    )

    db.add(account)
    db.flush()

    return account
