from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import httpx
import pytest

from app.api.deps import get_current_user
from app.api.routes import dashboard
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
async def test_dashboard_rejects_unauthenticated_request(client):
    app.dependency_overrides[get_db] = lambda: MagicMock()

    response = await client.get("/dashboard")

    assert response.status_code == 401
    assert response.json()["detail"] == "Authentication required"


@pytest.mark.anyio
async def test_dashboard_returns_user_metrics(
    client,
    authenticated_user,
    monkeypatch,
):
    dashboard_data = {
        "wallet_id": str(uuid4()),
        "currency": "NGN",
        "wallet_status": "ACTIVE",
        "balance_kobo": 500000,
        "total_funded_kobo": 1000000,
        "total_allocated_kobo": 600000,
        "total_paid_out_kobo": 400000,
        "pending_payouts_count": 2,
        "failed_payouts_count": 1,
        "successful_payouts_count": 3,
    }

    def mock_get_dashboard(**kwargs):
        assert kwargs["user_id"] == authenticated_user
        return dashboard_data

    monkeypatch.setattr(dashboard, "get_dashboard", mock_get_dashboard)

    response = await client.get("/dashboard")

    assert response.status_code == 200
    assert response.json() == dashboard_data


@pytest.mark.anyio
async def test_dashboard_returns_404_when_wallet_missing(
    client,
    authenticated_user,
    monkeypatch,
):
    def mock_get_dashboard(**kwargs):
        raise ValueError("Wallet not found")

    monkeypatch.setattr(dashboard, "get_dashboard", mock_get_dashboard)

    response = await client.get("/dashboard")

    assert response.status_code == 404
    assert response.json()["detail"] == "Wallet not found"
