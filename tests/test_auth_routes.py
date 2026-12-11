from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import httpx
import pytest

from app.db.session import get_db
from app.main import app
from app.services import auth as auth_service


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def reset_dependency_overrides():
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()


@pytest.fixture
async def client():
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as test_client:
        yield test_client


@pytest.mark.anyio
async def test_login_returns_tokens_and_records_login(
    client,
    monkeypatch,
):
    user_id = uuid4()
    local_user = SimpleNamespace(
        id=user_id,
        email="student@example.com",
        full_name="Test Student",
    )
    db = MagicMock()
    db.scalar.return_value = local_user
    app.dependency_overrides[get_db] = lambda: db

    session = SimpleNamespace(
        access_token="test-access-token",
        refresh_token="test-refresh-token",
        expires_in=3600,
    )
    auth_response = SimpleNamespace(
        session=session,
        user=SimpleNamespace(id=user_id),
    )

    monkeypatch.setattr(
        auth_service.supabase.auth,
        "sign_in_with_password",
        lambda credentials: auth_response,
    )

    notification = MagicMock()
    audit = MagicMock()
    email = MagicMock()

    monkeypatch.setattr(auth_service, "create_notification", notification)
    monkeypatch.setattr(auth_service, "record_audit_event", audit)
    monkeypatch.setattr(auth_service, "send_login_alert_email", email)

    response = await client.post(
        "/auth/login",
        json={
            "email": "student@example.com",
            "password": "test-password",
        },
    )

    assert response.status_code == 200
    assert response.json() == {
        "access_token": "test-access-token",
        "refresh_token": "test-refresh-token",
        "token_type": "bearer",
        "expires_in": 3600,
    }

    notification.assert_called_once()
    audit.assert_called_once()
    email.assert_called_once_with(
        email="student@example.com",
        full_name="Test Student",
    )
    db.commit.assert_called_once()


@pytest.mark.anyio
async def test_login_rejects_invalid_credentials(client, monkeypatch):
    db = MagicMock()
    app.dependency_overrides[get_db] = lambda: db

    def reject_login(credentials):
        raise Exception("Invalid credentials")

    monkeypatch.setattr(
        auth_service.supabase.auth,
        "sign_in_with_password",
        reject_login,
    )

    response = await client.post(
        "/auth/login",
        json={
            "email": "student@example.com",
            "password": "wrong-password",
        },
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"


@pytest.mark.anyio
async def test_login_succeeds_when_notification_or_audit_fails(
    client,
    monkeypatch,
):
    user_id = uuid4()
    local_user = SimpleNamespace(
        id=user_id,
        email="student@example.com",
        full_name="Test Student",
    )
    db = MagicMock()
    db.scalar.return_value = local_user
    app.dependency_overrides[get_db] = lambda: db

    session = SimpleNamespace(
        access_token="test-access-token",
        refresh_token="test-refresh-token",
        expires_in=3600,
    )
    auth_response = SimpleNamespace(
        session=session,
        user=SimpleNamespace(id=user_id),
    )

    monkeypatch.setattr(
        auth_service.supabase.auth,
        "sign_in_with_password",
        lambda credentials: auth_response,
    )
    monkeypatch.setattr(
        auth_service,
        "create_notification",
        MagicMock(side_effect=Exception("Notification failed")),
    )
    email = MagicMock()
    monkeypatch.setattr(auth_service, "send_login_alert_email", email)

    response = await client.post(
        "/auth/login",
        json={
            "email": "student@example.com",
            "password": "test-password",
        },
    )

    assert response.status_code == 200
    assert response.json()["access_token"] == "test-access-token"
    db.rollback.assert_called_once()
    email.assert_not_called()
