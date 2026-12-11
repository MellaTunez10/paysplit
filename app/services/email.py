import httpx

from app.core.config import settings


def send_welcome_email(email: str, full_name: str) -> None:
    url = "https://api.brevo.com/v3/smtp/email"

    payload = {
        "sender": {
            "name": settings.APP_NAME,
            "email": settings.EMAIL_FROM,
        },
        "to": [{"email": email, "name": full_name}],
        "subject": "Welcome to PaySplit!",
        "htmlContent": f"""
            <h2>Welcome to PaySplit, {full_name}!</h2>
            <p>Your account has been created successfully.</p>
            <p>We're glad to have you with us.</p>
        """,
    }

    headers = {
        "accept": "application/json",
        "api-key": settings.BREVO_API_KEY,
        "content-type": "application/json",
    }

    try:
        response = httpx.post(
            url,
            json=payload,
            headers=headers,
            timeout=10.0,
        )
        response.raise_for_status()
    except httpx.HTTPError:
        # Email failure must not interrupt registration.
        return


def send_login_alert_email(email: str, full_name: str) -> None:
    url = "https://api.brevo.com/v3/smtp/email"

    payload = {
        "sender": {
            "name": settings.APP_NAME,
            "email": settings.EMAIL_FROM,
        },
        "to": [{"email": email, "name": full_name}],
        "subject": "New login to your PaySplit account",
        "htmlContent": f"""
            <h2>New login detected</h2>
            <p>Hello {full_name},</p>
            <p>Your PaySplit account was just accessed successfully.</p>
            <p>If this wasn't you, please secure your account immediately.</p>
        """,
    }

    headers = {
        "accept": "application/json",
        "api-key": settings.BREVO_API_KEY,
        "content-type": "application/json",
    }

    try:
        response = httpx.post(
            url,
            json=payload,
            headers=headers,
            timeout=10.0,
        )
        response.raise_for_status()
    except httpx.HTTPError:
        return
