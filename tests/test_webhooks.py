from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest

from app.api.routes import webhooks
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
    app.dependency_overrides[get_db] = lambda: MagicMock()

    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as test_client:
        yield test_client


@pytest.fixture
def successful_funding():
    return SimpleNamespace(
        payment_reference="PSF-TEST123",
        status="PAID",
    )


def valid_event():
    return {
        "eventType": "SUCCESSFUL_TRANSACTION",
        "eventData": {
            "paymentReference": "PSF-TEST123",
        },
    }


@pytest.mark.anyio
async def test_webhook_rejects_missing_production_signature(
    client,
    monkeypatch,
):
    monkeypatch.setattr(webhooks.settings, "APP_ENV", "production")

    response = await client.post(
        "/webhooks/monnify",
        json=valid_event(),
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Missing webhook signature."


@pytest.mark.anyio
async def test_webhook_rejects_invalid_signature(
    client,
    monkeypatch,
):
    monkeypatch.setattr(webhooks.settings, "APP_ENV", "production")
    monkeypatch.setattr(
        webhooks.monnify,
        "verify_webhook_signature",
        lambda payload, signature: False,
    )

    response = await client.post(
        "/webhooks/monnify",
        json=valid_event(),
        headers={"monnify-signature": "invalid-signature"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid webhook signature."


@pytest.mark.anyio
async def test_webhook_processes_unsigned_sandbox_event(
    client,
    monkeypatch,
    successful_funding,
):
    monkeypatch.setattr(webhooks.settings, "APP_ENV", "development")

    def mock_process_funding_webhook(payment_reference, db):
        assert payment_reference == "PSF-TEST123"
        return successful_funding

    monkeypatch.setattr(
        webhooks,
        "process_funding_webhook",
        mock_process_funding_webhook,
    )

    response = await client.post(
        "/webhooks/monnify",
        json=valid_event(),
    )

    assert response.status_code == 200
    assert response.json() == {
        "status": "processed",
        "payment_reference": "PSF-TEST123",
        "funding_status": "PAID",
    }


@pytest.mark.anyio
async def test_webhook_processes_valid_signed_production_event(
    client,
    monkeypatch,
    successful_funding,
):
    monkeypatch.setattr(webhooks.settings, "APP_ENV", "production")
    monkeypatch.setattr(
        webhooks.monnify,
        "verify_webhook_signature",
        lambda payload, signature: signature == "valid-signature",
    )
    monkeypatch.setattr(
        webhooks,
        "process_funding_webhook",
        lambda payment_reference, db: successful_funding,
    )

    response = await client.post(
        "/webhooks/monnify",
        json=valid_event(),
        headers={"monnify-signature": "valid-signature"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "processed"


@pytest.mark.anyio
async def test_webhook_ignores_non_successful_events(
    client,
    monkeypatch,
):
    monkeypatch.setattr(
        webhooks,
        "process_funding_webhook",
        lambda **kwargs: pytest.fail("Funding must not be processed for this event"),
    )

    response = await client.post(
        "/webhooks/monnify",
        json={
            "eventType": "FAILED_TRANSACTION",
            "eventData": {
                "paymentReference": "PSF-TEST123",
            },
        },
    )

    assert response.status_code == 200
    assert response.json() == {"status": "ignored"}


@pytest.mark.anyio
async def test_webhook_rejects_invalid_json(client):
    response = await client.post(
        "/webhooks/monnify",
        content=b"not-valid-json",
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid webhook payload."


@pytest.mark.anyio
async def test_webhook_rejects_non_object_payload(client):
    response = await client.post(
        "/webhooks/monnify",
        json=["invalid", "event"],
    )

    assert response.status_code == 400


@pytest.mark.anyio
async def test_webhook_rejects_missing_event_data(client):
    response = await client.post(
        "/webhooks/monnify",
        json={"eventType": "SUCCESSFUL_TRANSACTION"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid webhook event data."


@pytest.mark.anyio
async def test_webhook_rejects_missing_payment_reference(client):
    response = await client.post(
        "/webhooks/monnify",
        json={
            "eventType": "SUCCESSFUL_TRANSACTION",
            "eventData": {},
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Missing payment reference."


@pytest.mark.anyio
async def test_webhook_acknowledges_unknown_payment_reference(
    client,
    monkeypatch,
):
    def mock_process_funding_webhook(**kwargs):
        raise ValueError("Funding record not found")

    monkeypatch.setattr(
        webhooks,
        "process_funding_webhook",
        mock_process_funding_webhook,
    )

    response = await client.post(
        "/webhooks/monnify",
        json=valid_event(),
    )

    assert response.status_code == 200
    assert response.json() == {"status": "ignored"}


@pytest.mark.anyio
async def test_webhook_handles_funding_verification_failure(
    client,
    monkeypatch,
):
    def mock_process_funding_webhook(**kwargs):
        raise ValueError("Payment has not been completed")

    monkeypatch.setattr(
        webhooks,
        "process_funding_webhook",
        mock_process_funding_webhook,
    )

    response = await client.post(
        "/webhooks/monnify",
        json=valid_event(),
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Funding verification failed."


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("exception", "expected_status"),
    [
        (MonnifyTimeoutError("timeout"), 503),
        (MonnifyUnavailableError("unavailable"), 503),
        (MonnifyAPIError("provider error"), 502),
    ],
)
async def test_webhook_handles_provider_errors(
    client,
    monkeypatch,
    exception,
    expected_status,
):
    def mock_process_funding_webhook(**kwargs):
        raise exception

    monkeypatch.setattr(
        webhooks,
        "process_funding_webhook",
        mock_process_funding_webhook,
    )

    response = await client.post(
        "/webhooks/monnify",
        json=valid_event(),
    )

    assert response.status_code == expected_status


@pytest.mark.anyio
async def test_dojah_webhook_rejects_missing_signature(client, monkeypatch):
    monkeypatch.setattr(
        webhooks.dojah,
        "verify_webhook_signature",
        lambda raw_body, signature: False,
    )

    response = await client.post(
        "/webhooks/dojah",
        json={"reference_id": "test-reference"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid webhook signature."


@pytest.mark.anyio
async def test_dojah_webhook_rejects_invalid_signature(client, monkeypatch):
    monkeypatch.setattr(
        webhooks.dojah,
        "verify_webhook_signature",
        lambda raw_body, signature: False,
    )

    response = await client.post(
        "/webhooks/dojah",
        json={"reference_id": "test-reference"},
        headers={"x-dojah-signature": "invalid"},
    )

    assert response.status_code == 401


@pytest.mark.anyio
async def test_dojah_webhook_processes_valid_signed_event(
    client,
    monkeypatch,
):
    monkeypatch.setattr(
        webhooks.dojah,
        "verify_webhook_signature",
        lambda raw_body, signature: signature == "valid-signature",
    )

    def mock_process(payload, db):
        assert payload["reference_id"] == "test-reference"
        return {"status": "verified"}

    monkeypatch.setattr(webhooks, "process_kyc_webhook", mock_process)

    response = await client.post(
        "/webhooks/dojah",
        json={"reference_id": "test-reference"},
        headers={"x-dojah-signature": "valid-signature"},
    )

    assert response.status_code == 200
    assert response.json() == {"status": "verified"}


@pytest.mark.anyio
async def test_dojah_webhook_rejects_invalid_json(client, monkeypatch):
    monkeypatch.setattr(
        webhooks.dojah,
        "verify_webhook_signature",
        lambda raw_body, signature: True,
    )

    response = await client.post(
        "/webhooks/dojah",
        content=b"not-valid-json",
        headers={"x-dojah-signature": "valid"},
    )

    assert response.status_code == 400


@pytest.mark.anyio
async def test_dojah_webhook_rejects_non_object_payload(client, monkeypatch):
    monkeypatch.setattr(
        webhooks.dojah,
        "verify_webhook_signature",
        lambda raw_body, signature: True,
    )

    response = await client.post(
        "/webhooks/dojah",
        json=["invalid"],
        headers={"x-dojah-signature": "valid"},
    )

    assert response.status_code == 400


@pytest.mark.anyio
async def test_dojah_webhook_rejects_invalid_kyc_payload(client, monkeypatch):
    monkeypatch.setattr(
        webhooks.dojah,
        "verify_webhook_signature",
        lambda raw_body, signature: True,
    )

    def mock_process(payload, db):
        raise ValueError("Missing KYC reference")

    monkeypatch.setattr(webhooks, "process_kyc_webhook", mock_process)

    response = await client.post(
        "/webhooks/dojah",
        json={},
        headers={"x-dojah-signature": "valid"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid KYC webhook payload."


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("event_type", "expected_status"),
    [
        ("SUCCESSFUL_DISBURSEMENT", "SUCCESS"),
        ("FAILED_DISBURSEMENT", "FAILED"),
        ("REVERSED_DISBURSEMENT", "REVERSED"),
    ],
)
async def test_webhook_processes_disbursement_events(
    client,
    monkeypatch,
    event_type,
    expected_status,
):
    def mock_process_payout_webhook(**kwargs):
        assert kwargs["provider_reference"] == "PSP-TEST123"
        assert kwargs["amount"] == 3000
        assert kwargs["currency"] == "NGN"
        assert kwargs["provider_status"] == expected_status
        assert kwargs["transaction_reference"] == "MONNIFY-TXN-123"

        return SimpleNamespace(
            provider_reference="PSP-TEST123",
            status=expected_status,
        )

    monkeypatch.setattr(
        webhooks,
        "process_payout_webhook",
        mock_process_payout_webhook,
    )

    response = await client.post(
        "/webhooks/monnify",
        json={
            "eventType": event_type,
            "eventData": {
                "reference": "PSP-TEST123",
                "amount": 3000,
                "currency": "NGN",
                "transactionReference": "MONNIFY-TXN-123",
            },
        },
    )

    assert response.status_code == 200
    assert response.json() == {
        "status": "processed",
        "provider_reference": "PSP-TEST123",
        "transfer_status": expected_status,
    }


@pytest.mark.anyio
async def test_payout_webhook_rejects_missing_reference(client):
    response = await client.post(
        "/webhooks/monnify",
        json={
            "eventType": "SUCCESSFUL_DISBURSEMENT",
            "eventData": {
                "amount": 3000,
                "currency": "NGN",
            },
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Missing payout reference."


@pytest.mark.anyio
async def test_payout_webhook_rejects_missing_amount_or_currency(client):
    response = await client.post(
        "/webhooks/monnify",
        json={
            "eventType": "SUCCESSFUL_DISBURSEMENT",
            "eventData": {
                "reference": "PSP-TEST123",
            },
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Missing payout amount or currency."


@pytest.mark.anyio
async def test_payout_webhook_rejects_amount_mismatch(
    client,
    monkeypatch,
):
    def mock_process_payout_webhook(**kwargs):
        raise ValueError("Payout amount does not match")

    monkeypatch.setattr(
        webhooks,
        "process_payout_webhook",
        mock_process_payout_webhook,
    )

    response = await client.post(
        "/webhooks/monnify",
        json={
            "eventType": "SUCCESSFUL_DISBURSEMENT",
            "eventData": {
                "reference": "PSP-TEST123",
                "amount": 2999,
                "currency": "NGN",
            },
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Payout verification failed."


@pytest.mark.anyio
async def test_payout_webhook_ignores_unknown_reference(
    client,
    monkeypatch,
):
    def mock_process_payout_webhook(**kwargs):
        raise ValueError("Payout transfer not found")

    monkeypatch.setattr(
        webhooks,
        "process_payout_webhook",
        mock_process_payout_webhook,
    )

    response = await client.post(
        "/webhooks/monnify",
        json={
            "eventType": "SUCCESSFUL_DISBURSEMENT",
            "eventData": {
                "reference": "UNKNOWN-REFERENCE",
                "amount": 3000,
                "currency": "NGN",
            },
        },
    )

    assert response.status_code == 200
    assert response.json() == {"status": "ignored"}
