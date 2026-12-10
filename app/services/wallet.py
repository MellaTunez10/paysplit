from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.ledger import LedgerAccount
from app.models.wallet import Wallet


def create_wallet(user_id: UUID, db: Session) -> Wallet:
    # Return the existing wallet if the user already has one.
    existing_wallet = db.scalar(select(Wallet).where(Wallet.user_id == user_id))

    if existing_wallet is not None:
        return existing_wallet

    try:
        # Create a dedicated liability account for this wallet.
        ledger_account = LedgerAccount(
            code=f"WALLET_{user_id.hex}",
            name=f"Customer Wallet - {user_id}",
            account_type="LIABILITY",
        )

        db.add(ledger_account)
        db.flush()

        # Create the wallet linked to its ledger account.
        wallet = Wallet(
            user_id=user_id,
            ledger_account_id=ledger_account.id,
            currency="NGN",
            status="ACTIVE",
        )

        db.add(wallet)
        db.commit()
        db.refresh(wallet)

        return wallet

    except Exception:
        db.rollback()
        raise
