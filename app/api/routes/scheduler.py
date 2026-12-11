import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.services.scheduler import process_paid_fundings

router = APIRouter(prefix="/internal/scheduler", tags=["Internal Scheduler"])


@router.post("/process-paid-fundings")
def process_scheduled_fundings(
    db: Annotated[Session, Depends(get_db)],
    scheduler_secret: Annotated[
        str | None,
        Header(alias="X-Scheduler-Secret"),
    ] = None,
    batch_size: Annotated[int, Query(ge=1, le=50)] = 20,
):
    if not settings.SCHEDULER_SECRET:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Scheduler is not configured.",
        )

    if not scheduler_secret or not hmac.compare_digest(
        scheduler_secret,
        settings.SCHEDULER_SECRET,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid scheduler credentials.",
        )

    return process_paid_fundings(db, batch_size=batch_size)
