from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.limiter import limiter
from app.db.session import get_db
from app.schemas.auth import (
    ForgotPassword,
    PasswordReset,
    ResendVerification,
    TokenRefresh,
    TokenResponse,
    UserLogin,
    UserLogout,
    UserRegister,
    UserResponse,
)
from app.services.auth import (
    forgot_password,
    login_user,
    logout_user,
    refresh_user_session,
    register_user,
    resend_verification_email,
    reset_password,
)

router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
)


@router.get("/me")
def get_me(
    current_user: Annotated[Any, Depends(get_current_user)],
):
    return {
        "id": str(current_user.id),
        "email": current_user.email,
    }


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("5/minute")
def register(
    request: Request,
    data: UserRegister,
    db: Annotated[Session, Depends(get_db)],
):
    return register_user(data, db)


@router.post("/login", response_model=TokenResponse)
@limiter.limit("5/minute")
def login(
    request: Request,
    data: UserLogin,
    db: Annotated[Session, Depends(get_db)],
):
    return login_user(data, db)


@router.post("/refresh")
def refresh(
    data: TokenRefresh,
):
    return refresh_user_session(data.refresh_token)


@router.post("/logout")
def logout(data: UserLogout):
    return logout_user(
        access_token=data.access_token,
        refresh_token=data.refresh_token,
    )


@router.post("/forgot-password")
@limiter.limit("3/minute")
def request_password_reset(request: Request, data: ForgotPassword):
    return forgot_password(str(data.email))


@router.post("/reset-password")
@limiter.limit("5/minute")
def update_password(request: Request, data: PasswordReset):
    return reset_password(
        access_token=data.access_token,
        refresh_token=data.refresh_token,
        new_password=data.new_password,
    )


@router.post("/resend-verification")
@limiter.limit("3/minute")
def resend_verification(request: Request, data: ResendVerification):
    return resend_verification_email(str(data.email))
