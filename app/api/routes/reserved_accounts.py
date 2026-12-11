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
from app.schemas.reserved_account import (
    ReservedAccountCreateRequest,
    ReservedAccountResponse,
)
from app.services.reserved_account import create_reserved_account

router = APIRouter(prefix="/reserved-accounts", tags=["Reserved Accounts"])


@router.post(
    "",
    response_model=ReservedAccountResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("3/hour")
def reserve_salary_account(
    request: Request,
    data: ReservedAccountCreateRequest,
    current_user: Annotated[Any, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    try:
        return create_reserved_account(
            user_id=UUID(str(current_user.id)),
            identity_number=data.identity_number,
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
            detail="Reserved account creation timed out."
            "Please check your account before retrying.",
        ) from exc

    except MonnifyUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Payment provider is temporarily unavailable.",
        ) from exc

    except MonnifyAPIError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Payment provider could not create the reserved account.",
        ) from exc
