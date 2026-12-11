from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.limiter import limiter
from app.db.session import get_db
from app.providers.monnify import (
    MonnifyAPIError,
    MonnifyTimeoutError,
    MonnifyUnavailableError,
)
from app.schemas.wallet import (
    WalletFundingRequest,
    WalletFundingResponse,
    WalletFundingVerificationRequest,
    WalletFundingVerificationResponse,
    WalletResponse,
)
from app.services.funding import create_funding, verify_funding
from app.services.wallet import get_user_wallet

router = APIRouter(prefix="/wallet", tags=["Wallet"])


@router.post(
    "/fund",
    response_model=WalletFundingResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("5/hour")
def initialize_wallet_funding(
    request: Request,
    data: WalletFundingRequest,
    current_user: Annotated[Any, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    try:
        return create_funding(
            user_id=UUID(str(current_user.id)),
            amount_kobo=data.amount_kobo,
            db=db,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    except MonnifyTimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Payment initialization timed out."
            "Your request may still be pending.",
        ) from exc

    except MonnifyUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Payment provider is temporarily unavailable.",
        ) from exc

    except MonnifyAPIError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Payment provider could not initialize the transaction.",
        ) from exc


@router.post(
    "/fund/verify",
    response_model=WalletFundingVerificationResponse,
    status_code=status.HTTP_200_OK,
)
@limiter.limit("10/hour")
def verify_wallet_funding(
    request: Request,
    data: WalletFundingVerificationRequest,
    current_user: Annotated[Any, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    try:
        funding = verify_funding(
            user_id=UUID(str(current_user.id)),
            payment_reference=data.payment_reference,
            db=db,
        )

        if funding.status != "PAID" or funding.paid_at is None:
            raise ValueError("Funding verification was unsuccessful")

        return {
            "payment_reference": funding.payment_reference,
            "transaction_reference": funding.transaction_reference,
            "amount_kobo": funding.amount_kobo,
            "currency": funding.currency,
            "status": funding.status,
            "paid_at": funding.paid_at,
        }

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    except MonnifyTimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Payment verification timed out. Please try again.",
        ) from exc

    except MonnifyUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Payment provider is temporarily unavailable.",
        ) from exc

    except MonnifyAPIError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Payment provider could not verify the transaction.",
        ) from exc


@router.get(
    "",
    response_model=WalletResponse,
    status_code=status.HTTP_200_OK,
)
def retrieve_wallet(
    current_user: Annotated[Any, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    try:
        return get_user_wallet(
            user_id=UUID(str(current_user.id)),
            db=db,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
