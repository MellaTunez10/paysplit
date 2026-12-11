from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.payout_transfer import PayoutTransfer
from app.models.split_run import SplitAllocation, SplitRun
from app.models.wallet import Wallet
from app.providers.monnify import (
    MonnifyAPIError,
    MonnifyTimeoutError,
    MonnifyUnavailableError,
)
from app.schemas.payout import (
    PayoutAuthorizationRequest,
    PayoutTransferResponse,
    RunNowResponse,
)
from app.services.payout import (
    authorize_payout_transfer,
    reconcile_transfer_status,
    run_now,
)

router = APIRouter(prefix="/payouts", tags=["Payouts"])


@router.post(
    "/{transfer_id}/reconcile",
    response_model=PayoutTransferResponse,
)
def reconcile_payout(
    transfer_id: UUID,
    current_user: Annotated[Any, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    user_id = UUID(str(current_user.id))

    statement = (
        select(PayoutTransfer)
        .join(
            SplitAllocation,
            PayoutTransfer.allocation_id == SplitAllocation.id,
        )
        .join(
            SplitRun,
            SplitAllocation.split_run_id == SplitRun.id,
        )
        .join(
            Wallet,
            SplitRun.wallet_id == Wallet.id,
        )
        .where(
            PayoutTransfer.id == transfer_id,
            Wallet.user_id == user_id,
        )
    )

    transfer = db.scalar(statement)

    if transfer is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payout transfer not found.",
        )

    try:
        return reconcile_transfer_status(
            transfer_id=transfer_id,
            db=db,
        )

    except ValueError as exc:
        if str(exc) == "Payout transfer not found":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Payout transfer not found.",
            ) from exc

        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Payment provider returned an invalid transfer status.",
        ) from exc

    except MonnifyTimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Transfer status check timed out. Please retry.",
        ) from exc

    except MonnifyUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Payment provider is temporarily unavailable.",
        ) from exc

    except MonnifyAPIError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Payment provider could not verify the transfer.",
        ) from exc


@router.post(
    "/{transfer_id}/authorize",
    response_model=PayoutTransferResponse,
)
def authorize_payout(
    transfer_id: UUID,
    payload: PayoutAuthorizationRequest,
    current_user: Annotated[Any, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    user_id = UUID(str(current_user.id))

    statement = (
        select(PayoutTransfer)
        .join(
            SplitAllocation,
            PayoutTransfer.allocation_id == SplitAllocation.id,
        )
        .join(
            SplitRun,
            SplitAllocation.split_run_id == SplitRun.id,
        )
        .join(
            Wallet,
            SplitRun.wallet_id == Wallet.id,
        )
        .where(
            PayoutTransfer.id == transfer_id,
            Wallet.user_id == user_id,
        )
    )

    transfer = db.scalar(statement)

    if transfer is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payout transfer not found.",
        )

    try:
        return authorize_payout_transfer(
            transfer_id=transfer_id,
            authorization_code=payload.authorization_code.get_secret_value(),
            db=db,
        )

    except ValueError as exc:
        if str(exc) == "Transfer is not awaiting authorization":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc

        if str(exc) == "Payout transfer not found":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Payout transfer not found.",
            ) from exc

        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Payment provider returned an invalid authorization response.",
        ) from exc

    except MonnifyTimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Transfer authorization timed out."
            "Please check its status before retrying.",
        ) from exc

    except MonnifyUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Payment provider is temporarily unavailable.",
        ) from exc

    except MonnifyAPIError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Payment provider rejected the authorization request.",
        ) from exc


@router.post(
    "/split-runs/{split_run_id}/run-now",
    response_model=RunNowResponse,
)
def run_split_payouts(
    split_run_id: UUID,
    current_user: Annotated[Any, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    user_id = UUID(str(current_user.id))

    statement = (
        select(SplitRun)
        .join(Wallet, SplitRun.wallet_id == Wallet.id)
        .where(
            SplitRun.id == split_run_id,
            Wallet.user_id == user_id,
        )
    )

    split_run = db.scalar(statement)

    if split_run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Split run not found.",
        )

    try:
        transfers, skipped_count = run_now(split_run_id, db)

        return {
            "split_run_id": split_run_id,
            "transfers": transfers,
            "skipped_allocations": skipped_count,
        }

    except ValueError as exc:
        if str(exc) == "Split run not found":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Split run not found.",
            ) from exc

        raise
