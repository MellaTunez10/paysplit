from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import httpx
import pytest

from app.api.deps import get_current_user
from app.api.routes import wallet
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
async def test_wallet_funding_rejects_unauthenticated_request(client):
    app.dependency_overrides[get_db] = lambda: MagicMock()

    response = await client.post(
        "/wallet/fund",
        json={"amount_kobo": 500000},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Authentication required"


@pytest.mark.anyio
async def test_wallet_funding_initializes_successfully(
    client,
    authenticated_user,
    monkeypatch,
):
    def mock_create_funding(**kwargs):
        assert kwargs["user_id"] == authenticated_user
        assert kwargs["amount_kobo"] == 500000

        return {
            "payment_reference": "PSF-TEST123",
            "checkout_url": "https://sandbox.monnify.com/checkout/test",
            "amount_kobo": 500000,
            "currency": "NGN",
            "status": "PENDING",
        }

    monkeypatch.setattr(
        wallet,
        "create_funding",
        mock_create_funding,
    )

    response = await client.post(
        "/wallet/fund",
        json={"amount_kobo": 500000},
    )

    assert response.status_code == 201
    assert response.json() == {
        "payment_reference": "PSF-TEST123",
        "checkout_url": "https://sandbox.monnify.com/checkout/test",
        "amount_kobo": 500000,
        "currency": "NGN",
        "status": "PENDING",
    }


@pytest.mark.anyio
@pytest.mark.parametrize(
    "amount",
    [0, -100, True, 500.5, "500000"],
)
async def test_wallet_funding_rejects_invalid_amounts(
    client,
    authenticated_user,
    amount,
):
    response = await client.post(
        "/wallet/fund",
        json={"amount_kobo": amount},
    )

    assert response.status_code == 422


@pytest.mark.anyio
async def test_wallet_funding_handles_invalid_account(
    client,
    authenticated_user,
    monkeypatch,
):
    def mock_create_funding(**kwargs):
        raise ValueError("Active customer account not found")

    monkeypatch.setattr(
        wallet,
        "create_funding",
        mock_create_funding,
    )

    response = await client.post(
        "/wallet/fund",
        json={"amount_kobo": 500000},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Active customer account not found"


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("exception", "expected_status"),
    [
        (MonnifyTimeoutError("timeout"), 504),
        (MonnifyUnavailableError("unavailable"), 503),
        (MonnifyAPIError("provider error"), 502),
    ],
)
async def test_wallet_funding_handles_provider_errors(
    client,
    authenticated_user,
    monkeypatch,
    exception,
    expected_status,
):
    def mock_create_funding(**kwargs):
        raise exception

    monkeypatch.setattr(
        wallet,
        "create_funding",
        mock_create_funding,
    )

    response = await client.post(
        "/wallet/fund",
        json={"amount_kobo": 500000},
    )

    assert response.status_code == expected_status


@pytest.mark.anyio
async def test_wallet_verification_rejects_unauthenticated_request(client):
    app.dependency_overrides[get_db] = lambda: MagicMock()

    response = await client.post(
        "/wallet/fund/verify",
        json={"payment_reference": "PSF-TEST123"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Authentication required"


@pytest.mark.anyio
async def test_wallet_verification_succeeds(
    client,
    authenticated_user,
    monkeypatch,
):
    funding = SimpleNamespace(
        payment_reference="PSF-TEST123",
        transaction_reference="MNF-TEST123",
        amount_kobo=500000,
        currency="NGN",
        status="PAID",
        paid_at=datetime.now(UTC),
    )

    def mock_verify_funding(**kwargs):
        assert kwargs["user_id"] == authenticated_user
        assert kwargs["payment_reference"] == "PSF-TEST123"
        return funding

    monkeypatch.setattr(
        wallet,
        "verify_funding",
        mock_verify_funding,
    )

    response = await client.post(
        "/wallet/fund/verify",
        json={"payment_reference": "PSF-TEST123"},
    )

    assert response.status_code == 200
    assert response.json()["payment_reference"] == "PSF-TEST123"
    assert response.json()["transaction_reference"] == "MNF-TEST123"
    assert response.json()["amount_kobo"] == 500000
    assert response.json()["currency"] == "NGN"
    assert response.json()["status"] == "PAID"
    assert response.json()["paid_at"] is not None


@pytest.mark.anyio
async def test_wallet_verification_rejects_unpaid_funding(
    client,
    authenticated_user,
    monkeypatch,
):
    def mock_verify_funding(**kwargs):
        raise ValueError("Payment has not been completed")

    monkeypatch.setattr(
        wallet,
        "verify_funding",
        mock_verify_funding,
    )

    response = await client.post(
        "/wallet/fund/verify",
        json={"payment_reference": "PSF-TEST123"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Payment has not been completed"


@pytest.mark.anyio
async def test_wallet_verification_rejects_invalid_response(
    client,
    authenticated_user,
    monkeypatch,
):
    funding = SimpleNamespace(
        payment_reference="PSF-TEST123",
        transaction_reference="MNF-TEST123",
        amount_kobo=500000,
        currency="NGN",
        status="PENDING",
        paid_at=None,
    )

    monkeypatch.setattr(
        wallet,
        "verify_funding",
        lambda **kwargs: funding,
    )

    response = await client.post(
        "/wallet/fund/verify",
        json={"payment_reference": "PSF-TEST123"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Funding verification was unsuccessful"


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("exception", "expected_status"),
    [
        (MonnifyTimeoutError("timeout"), 504),
        (MonnifyUnavailableError("unavailable"), 503),
        (MonnifyAPIError("provider error"), 502),
    ],
)
async def test_wallet_verification_handles_provider_errors(
    client,
    authenticated_user,
    monkeypatch,
    exception,
    expected_status,
):
    def mock_verify_funding(**kwargs):
        raise exception

    monkeypatch.setattr(
        wallet,
        "verify_funding",
        mock_verify_funding,
    )

    response = await client.post(
        "/wallet/fund/verify",
        json={"payment_reference": "PSF-TEST123"},
    )

    assert response.status_code == expected_status


@pytest.mark.anyio
async def test_wallet_verification_rejects_empty_reference(
    client,
    authenticated_user,
):
    response = await client.post(
        "/wallet/fund/verify",
        json={"payment_reference": ""},
    )

    assert response.status_code == 422


@pytest.mark.anyio
async def test_wallet_retrieval_succeeds(
    client,
    authenticated_user,
    monkeypatch,
):
    wallet_data = {
        "id": str(uuid4()),
        "currency": "NGN",
        "status": "ACTIVE",
        "balance_kobo": 250000,
    }

    def mock_get_user_wallet(**kwargs):
        assert kwargs["user_id"] == authenticated_user
        return wallet_data

    monkeypatch.setattr(
        wallet,
        "get_user_wallet",
        mock_get_user_wallet,
    )

    response = await client.get("/wallet")

    assert response.status_code == 200
    assert response.json() == wallet_data


@pytest.mark.anyio
async def test_wallet_retrieval_rejects_unauthenticated_request(client):
    app.dependency_overrides[get_db] = lambda: MagicMock()

    response = await client.get("/wallet")

    assert response.status_code == 401
    assert response.json()["detail"] == "Authentication required"


@pytest.mark.anyio
async def test_wallet_retrieval_returns_404_when_wallet_missing(
    client,
    authenticated_user,
    monkeypatch,
):
    def mock_get_user_wallet(**kwargs):
        raise ValueError("Wallet not found")

    monkeypatch.setattr(
        wallet,
        "get_user_wallet",
        mock_get_user_wallet,
    )

    response = await client.get("/wallet")

    assert response.status_code == 404
    assert response.json()["detail"] == "Wallet not found"
