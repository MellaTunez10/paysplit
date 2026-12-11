from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.ledger import LedgerAccount
from app.models.wallet import Wallet
from app.services.ledger import get_account_balance


def get_user_wallet(user_id: UUID, db: Session) -> dict:
    wallet = db.scalar(select(Wallet).where(Wallet.user_id == user_id))

    if wallet is None:
        raise ValueError("Wallet not found")

    return {
        "id": wallet.id,
        "currency": wallet.currency,
        "status": wallet.status,
        "balance_kobo": get_account_balance(db, wallet.ledger_account_id),
    }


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
