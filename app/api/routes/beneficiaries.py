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
from app.schemas.beneficiary import (
    BeneficiaryCreateRequest,
    BeneficiaryResponse,
)
from app.services.beneficiary import (
    create_beneficiary,
    get_user_beneficiaries,
)

router = APIRouter(prefix="/beneficiaries", tags=["Beneficiaries"])


@router.post(
    "",
    response_model=BeneficiaryResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("5/hour")
def add_beneficiary(
    request: Request,
    data: BeneficiaryCreateRequest,
    current_user: Annotated[Any, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    try:
        return create_beneficiary(
            user_id=UUID(str(current_user.id)),
            account_number=data.account_number,
            bank_code=data.bank_code,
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
            detail="Bank account validation timed out. Please try again.",
        ) from exc

    except MonnifyUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Payment provider is temporarily unavailable.",
        ) from exc

    except MonnifyAPIError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Payment provider could not validate the bank account.",
        ) from exc


@router.get(
    "",
    response_model=list[BeneficiaryResponse],
    status_code=status.HTTP_200_OK,
)
def list_beneficiaries(
    current_user: Annotated[Any, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    return get_user_beneficiaries(
        user_id=UUID(str(current_user.id)),
        db=db,
    )
