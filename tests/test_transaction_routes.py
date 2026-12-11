from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import httpx
import pytest

from app.api.deps import get_current_user
from app.api.routes import transactions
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
async def test_transaction_history_rejects_unauthenticated_request(client):
    app.dependency_overrides[get_db] = lambda: MagicMock()

    response = await client.get("/transactions")

    assert response.status_code == 401
    assert response.json()["detail"] == "Authentication required"


@pytest.mark.anyio
async def test_transaction_history_returns_user_transactions(
    client,
    authenticated_user,
    monkeypatch,
):
    transaction_id = uuid4()

    history = {
        "items": [
            {
                "id": transaction_id,
                "type": "FUNDING",
                "reference": "PSF-TEST123",
                "amount_kobo": 500000,
                "currency": "NGN",
                "status": "PAID",
                "created_at": "2026-12-11T10:00:00Z",
            }
        ],
        "total": 1,
        "limit": 20,
        "offset": 0,
    }

    def mock_get_history(**kwargs):
        assert kwargs["user_id"] == authenticated_user
        assert kwargs["limit"] == 20
        assert kwargs["offset"] == 0
        return history

    monkeypatch.setattr(
        transactions,
        "get_transaction_history",
        mock_get_history,
    )

    response = await client.get("/transactions")

    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["type"] == "FUNDING"
    assert response.json()["items"][0]["reference"] == "PSF-TEST123"


@pytest.mark.anyio
async def test_transaction_history_supports_pagination(
    client,
    authenticated_user,
    monkeypatch,
):
    def mock_get_history(**kwargs):
        assert kwargs["user_id"] == authenticated_user
        assert kwargs["limit"] == 10
        assert kwargs["offset"] == 20

        return {
            "items": [],
            "total": 35,
            "limit": 10,
            "offset": 20,
        }

    monkeypatch.setattr(
        transactions,
        "get_transaction_history",
        mock_get_history,
    )

    response = await client.get("/transactions?limit=10&offset=20")

    assert response.status_code == 200
    assert response.json()["limit"] == 10
    assert response.json()["offset"] == 20


@pytest.mark.anyio
async def test_transaction_history_rejects_invalid_pagination(
    client,
    authenticated_user,
):
    response = await client.get("/transactions?limit=101")

    assert response.status_code == 422


@pytest.mark.anyio
async def test_transaction_history_returns_404_when_wallet_missing(
    client,
    authenticated_user,
    monkeypatch,
):
    def mock_get_history(**kwargs):
        raise ValueError("Wallet not found")

    monkeypatch.setattr(
        transactions,
        "get_transaction_history",
        mock_get_history,
    )

    response = await client.get("/transactions")

    assert response.status_code == 404
    assert response.json()["detail"] == "Wallet not found"


@pytest.mark.anyio
async def test_csv_statement_download(
    client,
    authenticated_user,
    monkeypatch,
):
    def mock_generate(**kwargs):
        assert kwargs["user_id"] == authenticated_user
        return b"Transaction ID,Type,Amount (Kobo)\n123,FUNDING,500000\n"

    monkeypatch.setattr(
        transactions,
        "generate_csv_statement",
        mock_generate,
    )

    response = await client.get("/transactions/statement.csv")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    assert b"500000" in response.content


@pytest.mark.anyio
async def test_pdf_statement_download(
    client,
    authenticated_user,
    monkeypatch,
):
    def mock_generate(**kwargs):
        assert kwargs["user_id"] == authenticated_user
        return b"%PDF-1.4 test statement"

    monkeypatch.setattr(
        transactions,
        "generate_pdf_statement",
        mock_generate,
    )

    response = await client.get("/transactions/statement.pdf")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert "attachment" in response.headers["content-disposition"]
    assert response.content.startswith(b"%PDF")


@pytest.mark.anyio
async def test_statement_download_requires_authentication(client):
    csv_response = await client.get("/transactions/statement.csv")
    pdf_response = await client.get("/transactions/statement.pdf")

    assert csv_response.status_code == 401
    assert pdf_response.status_code == 401


@pytest.mark.anyio
async def test_csv_statement_returns_404_when_wallet_missing(
    client,
    authenticated_user,
    monkeypatch,
):
    def mock_generate(**kwargs):
        raise ValueError("Wallet not found")

    monkeypatch.setattr(
        transactions,
        "generate_csv_statement",
        mock_generate,
    )

    response = await client.get("/transactions/statement.csv")

    assert response.status_code == 404
    assert response.json()["detail"] == "Wallet not found"
