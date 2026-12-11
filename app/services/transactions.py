from sqlalchemy import func, select, union_all
from sqlalchemy.orm import Session

from app.models.payout_transfer import PayoutTransfer
from app.models.split_run import SplitAllocation, SplitRun
from app.models.wallet import Wallet
from app.models.wallet_funding import WalletFunding


def get_transaction_history(
    db: Session,
    user_id,
    limit: int = 20,
    offset: int = 0,
) -> dict:
    wallet_id = db.scalar(select(Wallet.id).where(Wallet.user_id == user_id))

    if wallet_id is None:
        raise ValueError("Wallet not found")

    funding_query = select(
        WalletFunding.id.label("id"),
        WalletFunding.payment_reference.label("reference"),
        WalletFunding.amount_kobo.label("amount_kobo"),
        WalletFunding.currency.label("currency"),
        WalletFunding.status.label("status"),
        WalletFunding.created_at.label("created_at"),
        func.cast("FUNDING", type_=WalletFunding.status.type).label("type"),
    ).where(WalletFunding.wallet_id == wallet_id)

    payout_query = (
        select(
            PayoutTransfer.id.label("id"),
            PayoutTransfer.provider_reference.label("reference"),
            PayoutTransfer.amount_kobo.label("amount_kobo"),
            func.cast("NGN", type_=WalletFunding.currency.type).label("currency"),
            PayoutTransfer.status.label("status"),
            PayoutTransfer.created_at.label("created_at"),
            func.cast("PAYOUT", type_=WalletFunding.status.type).label("type"),
        )
        .join(
            SplitAllocation,
            PayoutTransfer.allocation_id == SplitAllocation.id,
        )
        .join(
            SplitRun,
            SplitAllocation.split_run_id == SplitRun.id,
        )
        .where(SplitRun.wallet_id == wallet_id)
    )

    transactions = union_all(funding_query, payout_query).subquery()

    total = db.scalar(select(func.count()).select_from(transactions)) or 0

    rows = (
        db.execute(
            select(transactions)
            .order_by(
                transactions.c.created_at.desc(),
                transactions.c.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )
        .mappings()
        .all()
    )

    return {
        "items": [dict(row) for row in rows],
        "total": int(total),
        "limit": limit,
        "offset": offset,
    }
