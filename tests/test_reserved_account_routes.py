from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import httpx
import pytest

from app.api.deps import get_current_user
from app.api.routes import reserved_accounts
from app.core.limiter import limiter
from app.db.session import get_db
from app.main import app
from app.providers.monnify import (
    MonnifyAPIError,
    MonnifyTimeoutError,
    MonnifyUnavailableError,
)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def reset_dependency_overrides():
    limiter._storage.reset()
    app.dependency_overrides.clear()

    yield

    app.dependency_overrides.clear()
    limiter._storage.reset()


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
async def test_reserved_account_rejects_unauthenticated_request(client):
    app.dependency_overrides[get_db] = lambda: MagicMock()

    response = await client.post(
        "/reserved-accounts",
        json={"identity_number": "22222222222"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Authentication required"


@pytest.mark.anyio
@pytest.mark.parametrize(
    "identity_number",
    [
        "",
        "1234567890",
        "123456789012",
        "1234567890A",
        "12345 78901",
    ],
)
async def test_reserved_account_rejects_invalid_identity_number(
    client,
    authenticated_user,
    identity_number,
):
    response = await client.post(
        "/reserved-accounts",
        json={"identity_number": identity_number},
    )

    assert response.status_code == 422


@pytest.mark.anyio
async def test_reserved_account_creates_successfully(
    client,
    authenticated_user,
    monkeypatch,
):
    def mock_create_reserved_account(**kwargs):
        assert kwargs["user_id"] == authenticated_user
        assert kwargs["identity_number"] == "22222222222"

        return {
            "account_reference": "PS-TEST123",
            "reservation_reference": "RES-001",
            "status": "ACTIVE",
            "accounts": [
                {
                    "bank_code": "058",
                    "bank_name": "GTBank",
                    "account_number": "0123456789",
                    "account_name": "Test User",
                }
            ],
        }

    monkeypatch.setattr(
        reserved_accounts,
        "create_reserved_account",
        mock_create_reserved_account,
    )

    response = await client.post(
        "/reserved-accounts",
        json={"identity_number": "22222222222"},
    )

    assert response.status_code == 201
    assert response.json() == {
        "account_reference": "PS-TEST123",
        "reservation_reference": "RES-001",
        "status": "ACTIVE",
        "accounts": [
            {
                "bank_code": "058",
                "bank_name": "GTBank",
                "account_number": "0123456789",
                "account_name": "Test User",
            }
        ],
    }


@pytest.mark.anyio
async def test_reserved_account_rejects_business_validation_error(
    client,
    authenticated_user,
    monkeypatch,
):
    def mock_create_reserved_account(**kwargs):
        raise ValueError("Complete KYC verification before creating a reserved account")

    monkeypatch.setattr(
        reserved_accounts,
        "create_reserved_account",
        mock_create_reserved_account,
    )

    response = await client.post(
        "/reserved-accounts",
        json={"identity_number": "22222222222"},
    )

    assert response.status_code == 400
    assert "Complete KYC verification" in response.json()["detail"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("exception", "expected_status"),
    [
        (MonnifyTimeoutError("timeout"), 504),
        (MonnifyUnavailableError("unavailable"), 503),
        (MonnifyAPIError("provider error"), 502),
    ],
)
async def test_reserved_account_handles_provider_errors(
    client,
    authenticated_user,
    monkeypatch,
    exception,
    expected_status,
):
    def mock_create_reserved_account(**kwargs):
        raise exception

    monkeypatch.setattr(
        reserved_accounts,
        "create_reserved_account",
        mock_create_reserved_account,
    )

    response = await client.post(
        "/reserved-accounts",
        json={"identity_number": "22222222222"},
    )

    assert response.status_code == expected_status
