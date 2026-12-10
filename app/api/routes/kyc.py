from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.schemas.kyc import (
    KYCIdentityRequest,
    KYCVerificationResponse,
)
from app.services.kyc import verify_identity

router = APIRouter(prefix="/kyc", tags=["KYC"])


@router.post(
    "/identity",
    response_model=KYCVerificationResponse,
    status_code=status.HTTP_200_OK,
)
def submit_identity(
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
