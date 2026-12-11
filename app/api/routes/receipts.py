from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.schemas.receipt import ReceiptResponse
from app.services.receipts import (
    get_funding_receipt,
    get_payout_receipt,
)

router = APIRouter(prefix="/receipts", tags=["Receipts"])


@router.get(
    "/fundings/{funding_id}",
    response_model=ReceiptResponse,
)
def retrieve_funding_receipt(
    funding_id: UUID,
    current_user: Annotated[Any, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    try:
        return get_funding_receipt(
            funding_id=funding_id,
            user_id=UUID(str(current_user.id)),
            db=db,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.get(
    "/payouts/{transfer_id}",
    response_model=ReceiptResponse,
)
def retrieve_payout_receipt(
    transfer_id: UUID,
    current_user: Annotated[Any, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    try:
        return get_payout_receipt(
            transfer_id=transfer_id,
            user_id=UUID(str(current_user.id)),
            db=db,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
