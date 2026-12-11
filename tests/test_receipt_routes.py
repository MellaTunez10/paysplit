from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_current_user
from app.db.session import get_db
from app.main import app


@pytest.fixture(autouse=True)
def clear_overrides():
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def authenticated_client():
    user = SimpleNamespace(id=uuid4())
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_db] = lambda: None
    return TestClient(app), user


def test_funding_receipt_success(authenticated_client, monkeypatch):
    client, user = authenticated_client
    funding_id = uuid4()
    paid_at = datetime.now(UTC)

    receipt = {
        "transaction_id": funding_id,
        "transaction_type": "FUNDING",
        "receipt_number": "FUND-PAY-123",
        "customer_name": "Test User",
        "customer_email": "test@example.com",
        "amount_kobo": 500000,
        "currency": "NGN",
        "status": "PAID",
        "reference": "PAY-123",
        "transaction_reference": "TX-123",
        "description": "Wallet funding",
        "issued_at": paid_at,
        "completed_at": paid_at,
    }

    def mock_get_receipt(funding_id, user_id, db):
        assert funding_id == funding_id_arg
        assert user_id == user.id
        return receipt

    funding_id_arg = funding_id
    monkeypatch.setattr(
        "app.api.routes.receipts.get_funding_receipt",
        mock_get_receipt,
    )

    response = client.get(f"/receipts/fundings/{funding_id}")

    assert response.status_code == 200
    assert response.json()["transaction_type"] == "FUNDING"
    assert response.json()["amount_kobo"] == 500000


def test_payout_receipt_success(authenticated_client, monkeypatch):
    client, user = authenticated_client
    transfer_id = uuid4()
    completed_at = datetime.now(UTC)

    receipt = {
        "transaction_id": transfer_id,
        "transaction_type": "PAYOUT",
        "receipt_number": "PAYOUT-REF-123",
        "customer_name": "Test User",
        "customer_email": "test@example.com",
        "amount_kobo": 250000,
        "currency": "NGN",
        "status": "SUCCESS",
        "reference": "REF-123",
        "transaction_reference": "TX-123",
        "description": "Beneficiary payout",
        "recipient_name": "Jane Doe",
        "recipient_bank": "Test Bank",
        "recipient_account_masked": "******1234",
        "issued_at": completed_at,
        "completed_at": completed_at,
    }

    def mock_get_receipt(transfer_id, user_id, db):
        assert transfer_id == transfer_id_arg
        assert user_id == user.id
        return receipt

    transfer_id_arg = transfer_id
    monkeypatch.setattr(
        "app.api.routes.receipts.get_payout_receipt",
        mock_get_receipt,
    )

    response = client.get(f"/receipts/payouts/{transfer_id}")

    assert response.status_code == 200
    assert response.json()["transaction_type"] == "PAYOUT"
    assert response.json()["recipient_account_masked"] == "******1234"


def test_receipt_requires_authentication(client):
    response = client.get(f"/receipts/fundings/{uuid4()}")

    assert response.status_code == 401


@pytest.mark.parametrize(
    ("path", "service_name"),
    [
        ("/receipts/fundings", "get_funding_receipt"),
        ("/receipts/payouts", "get_payout_receipt"),
    ],
)
def test_receipt_not_found(
    authenticated_client,
    monkeypatch,
    path,
    service_name,
):
    client, _ = authenticated_client

    def mock_get_receipt(*args, **kwargs):
        raise ValueError("Transaction not found")

    monkeypatch.setattr(
        f"app.api.routes.receipts.{service_name}",
        mock_get_receipt,
    )

    response = client.get(f"{path}/{uuid4()}")

    assert response.status_code == 404
