import logging
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.split_run import SplitRun
from app.models.wallet_funding import WalletFunding
from app.services.split_runner import run_split

logger = logging.getLogger(__name__)


def process_paid_fundings(db: Session, batch_size: int = 20) -> dict:
    eligible_funding = (
        select(SplitRun.id).where(SplitRun.funding_id == WalletFunding.id).exists()
    )

    funding_ids = db.scalars(
        select(WalletFunding.id)
        .where(
            WalletFunding.status == "PAID",
            WalletFunding.currency == "NGN",
            ~eligible_funding,
        )
        .order_by(
            WalletFunding.paid_at,
            WalletFunding.created_at,
            WalletFunding.id,
        )
        .limit(batch_size)
        .with_for_update(skip_locked=True)
    ).all()

    result = {
        "selected": len(funding_ids),
        "processed": 0,
        "failed": 0,
        "split_run_ids": [],
    }

    for funding_id in funding_ids:
        try:
            split_run = run_split(UUID(str(funding_id)), db)
            result["processed"] += 1
            result["split_run_ids"].append(str(split_run.id))
        except Exception:
            db.rollback()
            result["failed"] += 1
            logger.exception(
                "Scheduled split processing failed for funding %s",
                funding_id,
            )

    return result
