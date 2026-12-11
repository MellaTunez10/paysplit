from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import httpx
import pytest

from app.api.deps import get_current_user
from app.api.routes import notifications
from app.db.session import get_db
from app.main import app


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


@pytest.fixture
def authenticated_user():
    user_id = uuid4()
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=user_id)
    app.dependency_overrides[get_db] = lambda: MagicMock()
    return user_id


@pytest.mark.anyio
async def test_notifications_require_authentication(client):
    response = await client.get("/notifications")

    assert response.status_code == 401


@pytest.mark.anyio
async def test_user_can_list_own_notifications(
    client,
    authenticated_user,
    monkeypatch,
):
    created_at = datetime.now(UTC)
    notification = SimpleNamespace(
        id=uuid4(),
        title="New login",
        message="Your account was accessed successfully.",
        is_read=False,
        created_at=created_at,
    )

    def mock_get_notifications(**kwargs):
        assert kwargs["user_id"] == authenticated_user
        assert kwargs["limit"] == 10
        assert kwargs["offset"] == 5
        return [notification]

    monkeypatch.setattr(
        notifications,
        "get_user_notifications",
        mock_get_notifications,
    )

    response = await client.get("/notifications?limit=10&offset=5")

    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["title"] == "New login"
    assert response.json()[0]["is_read"] is False


@pytest.mark.anyio
async def test_user_can_mark_own_notification_as_read(
    client,
    authenticated_user,
    monkeypatch,
):
    notification_id = uuid4()
    notification = SimpleNamespace(
        id=notification_id,
        title="New login",
        message="Your account was accessed successfully.",
        is_read=True,
        created_at=datetime.now(UTC),
    )

    def mock_mark_as_read(**kwargs):
        assert kwargs["notification_id"] == notification_id
        assert kwargs["user_id"] == authenticated_user
        return notification

    monkeypatch.setattr(
        notifications,
        "mark_notification_as_read",
        mock_mark_as_read,
    )

    response = await client.patch(f"/notifications/{notification_id}/read")

    assert response.status_code == 200
    assert response.json()["is_read"] is True


@pytest.mark.anyio
async def test_user_cannot_read_another_users_notification(
    client,
    authenticated_user,
    monkeypatch,
):
    def mock_mark_as_read(**kwargs):
        assert kwargs["user_id"] == authenticated_user
        raise ValueError("Notification not found")

    monkeypatch.setattr(
        notifications,
        "mark_notification_as_read",
        mock_mark_as_read,
    )

    response = await client.patch(f"/notifications/{uuid4()}/read")

    assert response.status_code == 404
    assert response.json()["detail"] == "Notification not found"


@pytest.mark.anyio
async def test_notification_list_validates_pagination(
    client,
    authenticated_user,
):
    response = await client.get("/notifications?limit=500")

    assert response.status_code == 422
