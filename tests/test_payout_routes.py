from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import httpx
import pytest

from app.api.deps import get_current_user
from app.api.routes import payouts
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
    db = MagicMock()

    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=user_id)
    app.dependency_overrides[get_db] = lambda: db

    return user_id


def make_transfer():
    now = datetime.now(UTC)

    return SimpleNamespace(
        id=uuid4(),
        allocation_id=uuid4(),
        attempt_number=1,
        provider_reference="PSP-TEST-123",
        provider_transaction_reference="MONNIFY-TXN-123",
        amount_kobo=300_000,
        status="SUCCESS",
        failure_reason=None,
        created_at=now,
        updated_at=now,
        completed_at=now,
    )


@pytest.mark.anyio
async def test_reconcile_payout_requires_authentication(client):
    response = await client.post(f"/payouts/{uuid4()}/reconcile")

    assert response.status_code == 401


@pytest.mark.anyio
async def test_reconcile_payout_returns_404_for_unowned_transfer(
    client,
    authenticated_user,
):
    db = app.dependency_overrides[get_db]()
    db.scalar.return_value = None

    response = await client.post(f"/payouts/{uuid4()}/reconcile")

    assert response.status_code == 404
    assert response.json()["detail"] == "Payout transfer not found."


@pytest.mark.anyio
async def test_reconcile_payout_successfully(
    client,
    authenticated_user,
    monkeypatch,
):
    transfer = make_transfer()
    db = app.dependency_overrides[get_db]()
    db.scalar.return_value = transfer

    def mock_reconcile_transfer_status(**kwargs):
        assert kwargs["transfer_id"] == transfer.id
        assert kwargs["db"] is db
        return transfer

    monkeypatch.setattr(
        payouts,
        "reconcile_transfer_status",
        mock_reconcile_transfer_status,
    )

    response = await client.post(f"/payouts/{transfer.id}/reconcile")

    assert response.status_code == 200
    assert response.json() == {
        "id": str(transfer.id),
        "allocation_id": str(transfer.allocation_id),
        "attempt_number": 1,
        "provider_reference": "PSP-TEST-123",
        "provider_transaction_reference": "MONNIFY-TXN-123",
        "amount_kobo": 300_000,
        "status": "SUCCESS",
        "failure_reason": None,
        "created_at": transfer.created_at.isoformat().replace("+00:00", "Z"),
        "updated_at": transfer.updated_at.isoformat().replace("+00:00", "Z"),
        "completed_at": transfer.completed_at.isoformat().replace("+00:00", "Z"),
    }


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("provider_error", "expected_status"),
    [
        (MonnifyTimeoutError("timeout"), 503),
        (MonnifyUnavailableError("unavailable"), 503),
        (MonnifyAPIError("provider error"), 502),
    ],
)
async def test_reconcile_payout_maps_provider_errors(
    client,
    authenticated_user,
    monkeypatch,
    provider_error,
    expected_status,
):
    transfer = make_transfer()
    db = app.dependency_overrides[get_db]()
    db.scalar.return_value = transfer

    def mock_reconcile_transfer_status(**kwargs):
        raise provider_error

    monkeypatch.setattr(
        payouts,
        "reconcile_transfer_status",
        mock_reconcile_transfer_status,
    )

    response = await client.post(f"/payouts/{transfer.id}/reconcile")

    assert response.status_code == expected_status


@pytest.mark.anyio
async def test_reconcile_payout_maps_invalid_provider_response(
    client,
    authenticated_user,
    monkeypatch,
):
    transfer = make_transfer()
    db = app.dependency_overrides[get_db]()
    db.scalar.return_value = transfer

    def mock_reconcile_transfer_status(**kwargs):
        raise ValueError("Monnify returned a mismatched transfer reference")

    monkeypatch.setattr(
        payouts,
        "reconcile_transfer_status",
        mock_reconcile_transfer_status,
    )

    response = await client.post(f"/payouts/{transfer.id}/reconcile")

    assert response.status_code == 502
    assert response.json()["detail"] == (
        "Payment provider returned an invalid transfer status."
    )


@pytest.mark.anyio
async def test_authorize_payout_requires_authentication(client):
    response = await client.post(
        f"/payouts/{uuid4()}/authorize",
        json={"authorization_code": "123456"},
    )

    assert response.status_code == 401


@pytest.mark.anyio
@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"authorization_code": ""},
        {"authorization_code": None},
    ],
)
async def test_authorize_payout_validates_otp(
    client,
    authenticated_user,
    payload,
):
    response = await client.post(
        f"/payouts/{uuid4()}/authorize",
        json=payload,
    )

    assert response.status_code == 422


@pytest.mark.anyio
async def test_authorize_payout_returns_404_for_unowned_transfer(
    client,
    authenticated_user,
):
    db = app.dependency_overrides[get_db]()
    db.scalar.return_value = None

    response = await client.post(
        f"/payouts/{uuid4()}/authorize",
        json={"authorization_code": "123456"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Payout transfer not found."


@pytest.mark.anyio
async def test_authorize_payout_successfully(
    client,
    authenticated_user,
    monkeypatch,
):
    transfer = make_transfer()
    transfer.status = "IN_PROGRESS"

    db = app.dependency_overrides[get_db]()
    db.scalar.return_value = transfer

    def mock_authorize_payout_transfer(**kwargs):
        assert kwargs["transfer_id"] == transfer.id
        assert kwargs["authorization_code"] == "123456"
        assert kwargs["db"] is db
        return transfer

    monkeypatch.setattr(
        payouts,
        "authorize_payout_transfer",
        mock_authorize_payout_transfer,
    )

    response = await client.post(
        f"/payouts/{transfer.id}/authorize",
        json={"authorization_code": "123456"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "IN_PROGRESS"
    assert "authorization_code" not in response.json()
    assert "123456" not in response.text


@pytest.mark.anyio
async def test_authorize_payout_rejects_wrong_transfer_state(
    client,
    authenticated_user,
    monkeypatch,
):
    transfer = make_transfer()
    db = app.dependency_overrides[get_db]()
    db.scalar.return_value = transfer

    def mock_authorize_payout_transfer(**kwargs):
        raise ValueError("Transfer is not awaiting authorization")

    monkeypatch.setattr(
        payouts,
        "authorize_payout_transfer",
        mock_authorize_payout_transfer,
    )

    response = await client.post(
        f"/payouts/{transfer.id}/authorize",
        json={"authorization_code": "123456"},
    )

    assert response.status_code == 409


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("provider_error", "expected_status"),
    [
        (MonnifyTimeoutError("timeout"), 503),
        (MonnifyUnavailableError("unavailable"), 503),
        (MonnifyAPIError("invalid OTP"), 400),
    ],
)
async def test_authorize_payout_maps_provider_errors(
    client,
    authenticated_user,
    monkeypatch,
    provider_error,
    expected_status,
):
    transfer = make_transfer()
    db = app.dependency_overrides[get_db]()
    db.scalar.return_value = transfer

    def mock_authorize_payout_transfer(**kwargs):
        raise provider_error

    monkeypatch.setattr(
        payouts,
        "authorize_payout_transfer",
        mock_authorize_payout_transfer,
    )

    response = await client.post(
        f"/payouts/{transfer.id}/authorize",
        json={"authorization_code": "123456"},
    )

    assert response.status_code == expected_status


@pytest.mark.anyio
async def test_run_now_requires_authentication(client):
    response = await client.post(f"/payouts/split-runs/{uuid4()}/run-now")

    assert response.status_code == 401


@pytest.mark.anyio
async def test_run_now_returns_404_for_unowned_split_run(
    client,
    authenticated_user,
):
    db = app.dependency_overrides[get_db]()
    db.scalar.return_value = None

    response = await client.post(f"/payouts/split-runs/{uuid4()}/run-now")

    assert response.status_code == 404
    assert response.json()["detail"] == "Split run not found."


@pytest.mark.anyio
async def test_run_now_successfully_returns_transfers(
    client,
    authenticated_user,
    monkeypatch,
):
    transfer = make_transfer()
    split_run_id = uuid4()
    db = app.dependency_overrides[get_db]()
    db.scalar.return_value = SimpleNamespace(id=split_run_id)

    def mock_run_now(requested_split_run_id, session):
        assert requested_split_run_id == split_run_id
        assert session is db
        return [transfer], 2

    monkeypatch.setattr(payouts, "run_now", mock_run_now)

    response = await client.post(f"/payouts/split-runs/{split_run_id}/run-now")

    assert response.json()["split_run_id"] == str(split_run_id)
    assert len(response.json()["transfers"]) == 1
    assert response.json()["transfers"][0]["id"] == str(transfer.id)
    assert response.json()["transfers"][0]["status"] == "SUCCESS"
    assert response.json()["skipped_allocations"] == 2


@pytest.mark.anyio
async def test_run_now_handles_missing_split_run(
    client,
    authenticated_user,
    monkeypatch,
):
    split_run_id = uuid4()
    db = app.dependency_overrides[get_db]()
    db.scalar.return_value = SimpleNamespace(id=split_run_id)

    def mock_run_now(*args, **kwargs):
        raise ValueError("Split run not found")

    monkeypatch.setattr(payouts, "run_now", mock_run_now)

    response = await client.post(f"/payouts/split-runs/{split_run_id}/run-now")

    assert response.status_code == 404
