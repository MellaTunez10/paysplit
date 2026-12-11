from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session
from supabase import create_client

from app.core.config import settings
from app.core.supabase import supabase
from app.models.user import User
from app.schemas.auth import UserLogin, UserRegister
from app.services.audit import record_audit_event
from app.services.email import send_login_alert_email, send_welcome_email
from app.services.notifications import create_notification


def register_user(data: UserRegister, db: Session) -> User:
    # 1. Create the user in Supabase Auth
    try:
        auth_response = supabase.auth.sign_up(
            {
                "email": str(data.email),
                "password": data.password,
            }
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to register user",
        ) from exc

    if auth_response.user is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Registration could not be completed",
        )

    # 2. Create the corresponding local user profile
    new_user = User(
        id=auth_response.user.id,
        email=str(data.email),
        full_name=data.full_name,
        phone_number=data.phone_number,
    )

    try:
        db.add(new_user)
        db.commit()
        db.refresh(new_user)
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to create user profile",
        ) from exc

    # 3. Send the welcome email after the profile is saved
    send_welcome_email(
        email=new_user.email,
        full_name=new_user.full_name,
    )

    return new_user


def login_user(data: UserLogin, db: Session):
    try:
        auth_response = supabase.auth.sign_in_with_password(
            {
                "email": str(data.email),
                "password": data.password,
            }
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        ) from exc

    if auth_response.session is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unable to establish user session",
        )

    authenticated_user = getattr(auth_response, "user", None)
    local_user = None

    if authenticated_user is not None:
        try:
            local_user = db.scalar(select(User).where(User.id == authenticated_user.id))
            if local_user is not None:
                create_notification(
                    user_id=local_user.id,
                    title="New login",
                    message="Your PaySplit account was accessed successfully.",
                    db=db,
                )
                record_audit_event(
                    db=db,
                    action="USER_LOGIN",
                    actor_user_id=local_user.id,
                    entity_type="user",
                    entity_id=str(local_user.id),
                )
                db.commit()
        except Exception:
            db.rollback()
            local_user = None

    if local_user is not None:
        try:
            send_login_alert_email(
                email=local_user.email,
                full_name=local_user.full_name,
            )
        except Exception:
            pass

    return {
        "access_token": auth_response.session.access_token,
        "refresh_token": auth_response.session.refresh_token,
        "token_type": "bearer",
        "expires_in": auth_response.session.expires_in,
    }


def refresh_user_session(refresh_token: str):
    try:
        auth_response = supabase.auth.refresh_session(refresh_token)

    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token",
        ) from exc

    if auth_response.session is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unable to refresh user session",
        )

    return {
        "access_token": auth_response.session.access_token,
        "refresh_token": auth_response.session.refresh_token,
        "token_type": "bearer",
        "expires_in": auth_response.session.expires_in,
    }


def logout_user(access_token: str, refresh_token: str):
    client = create_client(
        settings.SUPABASE_URL,
        settings.SUPABASE_PUBLISHABLE_KEY,
    )

    try:
        client.auth.set_session(
            access_token,
            refresh_token,
        )

        client.auth.sign_out()

    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unable to log out",
        ) from exc

    return {"message": "Logged out successfully"}


def forgot_password(email: str):
    try:
        supabase.auth.reset_password_email(
            email,
            {
                "redirect_to": "http://localhost:3000/reset-password",
            },
        )

    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unable to process password reset request",
        ) from exc

    return {
        "message": "If an account exists with this email, "
        "a password reset link will be sent."
    }


def reset_password(
    access_token: str,
    refresh_token: str,
    new_password: str,
):
    client = create_client(
        settings.SUPABASE_URL,
        settings.SUPABASE_PUBLISHABLE_KEY,
    )

    try:
        client.auth.set_session(
            access_token,
            "",
        )

        client.auth.update_user({"password": new_password})

    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unable to reset password",
        ) from exc

    return {"message": "Password reset successfully"}


def resend_verification_email(email: str):
    try:
        supabase.auth.resend(
            {
                "type": "signup",
                "email": email,
            }
        )

    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unable to resend verification email",
        ) from exc

    return {
        "message": "If verification is available for this email,"
        "a new email will be sent."
    }
