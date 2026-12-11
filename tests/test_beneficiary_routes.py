from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import httpx
import pytest

from app.api.deps import get_current_user
from app.api.routes import beneficiaries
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
async def test_add_beneficiary_requires_authentication(client):
    response = await client.post(
        "/beneficiaries",
        json={
            "account_number": "0123456789",
            "bank_code": "058",
        },
    )

    assert response.status_code == 401


@pytest.mark.anyio
@pytest.mark.parametrize(
    "payload",
    [
        {"account_number": "123", "bank_code": "058"},
        {"account_number": "0123456789"},
        {"account_number": "0123456789", "bank_code": ""},
        {"account_number": "abcdefghij", "bank_code": "058"},
    ],
)
async def test_add_beneficiary_rejects_invalid_request(
    client,
    authenticated_user,
    payload,
):
    response = await client.post(
        "/beneficiaries",
        json=payload,
    )

    assert response.status_code == 422


@pytest.mark.anyio
async def test_add_beneficiary_successfully(
    client,
    authenticated_user,
    monkeypatch,
):
    beneficiary_id = uuid4()

    expected = {
        "id": str(beneficiary_id),
        "account_number": "0123456789",
        "account_name": "Verified Account Name",
        "bank_code": "058",
        "bank_name": "GTBank",
        "status": "ACTIVE",
    }

    def mock_create_beneficiary(**kwargs):
        assert kwargs["user_id"] == authenticated_user
        assert kwargs["account_number"] == "0123456789"
        assert kwargs["bank_code"] == "058"
        return expected

    monkeypatch.setattr(
        beneficiaries,
        "create_beneficiary",
        mock_create_beneficiary,
    )

    response = await client.post(
        "/beneficiaries",
        json={
            "account_number": "0123456789",
            "bank_code": "058",
        },
    )

    assert response.status_code == 201
    assert response.json() == expected


@pytest.mark.anyio
async def test_add_beneficiary_maps_value_error(
    client,
    authenticated_user,
    monkeypatch,
):
    def mock_create_beneficiary(**kwargs):
        raise ValueError("Beneficiary already exists")

    monkeypatch.setattr(
        beneficiaries,
        "create_beneficiary",
        mock_create_beneficiary,
    )

    response = await client.post(
        "/beneficiaries",
        json={
            "account_number": "0123456789",
            "bank_code": "058",
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Beneficiary already exists"


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("provider_error", "expected_status"),
    [
        (MonnifyTimeoutError("timeout"), 504),
        (MonnifyUnavailableError("unavailable"), 503),
        (MonnifyAPIError("provider error"), 502),
    ],
)
async def test_add_beneficiary_maps_provider_errors(
    client,
    authenticated_user,
    monkeypatch,
    provider_error,
    expected_status,
):
    def mock_create_beneficiary(**kwargs):
        raise provider_error

    monkeypatch.setattr(
        beneficiaries,
        "create_beneficiary",
        mock_create_beneficiary,
    )

    response = await client.post(
        "/beneficiaries",
        json={
            "account_number": "0123456789",
            "bank_code": "058",
        },
    )

    assert response.status_code == expected_status


@pytest.mark.anyio
async def test_list_beneficiaries_returns_authenticated_users_records(
    client,
    authenticated_user,
    monkeypatch,
):
    expected = [
        {
            "id": str(uuid4()),
            "account_number": "0123456789",
            "account_name": "Verified Account Name",
            "bank_code": "058",
            "bank_name": "GTBank",
            "status": "ACTIVE",
        }
    ]

    def mock_get_user_beneficiaries(**kwargs):
        assert kwargs["user_id"] == authenticated_user
        return expected

    monkeypatch.setattr(
        beneficiaries,
        "get_user_beneficiaries",
        mock_get_user_beneficiaries,
    )

    response = await client.get("/beneficiaries")

    assert response.status_code == 200
    assert response.json() == expected


@pytest.mark.anyio
async def test_list_beneficiaries_requires_authentication(client):
    response = await client.get("/beneficiaries")

    assert response.status_code == 401
