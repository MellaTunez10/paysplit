from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.limiter import limiter
from app.db.session import get_db
from app.schemas.kyc import (
    KYCIdentityRequest,
    KYCSessionRequest,
    KYCSessionResponse,
    KYCVerificationResponse,
)
from app.services.kyc import create_kyc_session, verify_identity

router = APIRouter(prefix="/kyc", tags=["KYC"])


@router.post(
    "/identity",
    response_model=KYCVerificationResponse,
    status_code=status.HTTP_200_OK,
)
@limiter.limit("5/hour")
def submit_identity(
    request: Request,
    data: KYCIdentityRequest,
    current_user: Annotated[Any, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    return verify_identity(
        user_id=UUID(str(current_user.id)),
        method=data.method,
        number=data.number,
        db=db,
    )


@router.post(
    "/session",
    response_model=KYCSessionResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("5/hour")
def start_kyc_session(
    request: Request,
    data: KYCSessionRequest,
    current_user: Annotated[Any, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    return create_kyc_session(
        user_id=UUID(str(current_user.id)),
        method=data.method,
        db=db,
    )
