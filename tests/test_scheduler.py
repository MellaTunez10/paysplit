from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import httpx
import pytest

from app.core.limiter import limiter
from app.db.session import get_db
from app.main import app
from app.services import scheduler


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def reset_overrides():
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
def db():
    session = MagicMock()
    app.dependency_overrides[get_db] = lambda: session
    return session


@pytest.mark.anyio
async def test_scheduler_returns_503_when_secret_is_not_configured(
    client,
    db,
    monkeypatch,
):
    monkeypatch.setattr(
        "app.api.routes.scheduler.settings.SCHEDULER_SECRET",
        "",
    )

    response = await client.post(
        "/internal/scheduler/process-paid-fundings",
    )

    assert response.status_code == 503


@pytest.mark.anyio
async def test_scheduler_rejects_invalid_secret(client, db, monkeypatch):
    monkeypatch.setattr(
        "app.api.routes.scheduler.settings.SCHEDULER_SECRET",
        "test-secret",
    )

    response = await client.post(
        "/internal/scheduler/process-paid-fundings",
        headers={"X-Scheduler-Secret": "wrong-secret"},
    )

    assert response.status_code == 401


@pytest.mark.anyio
async def test_scheduler_processes_fundings_with_valid_secret(
    client,
    db,
    monkeypatch,
):
    monkeypatch.setattr(
        "app.api.routes.scheduler.settings.SCHEDULER_SECRET",
        "test-secret",
    )

    expected = {
        "selected": 2,
        "processed": 2,
        "failed": 0,
        "split_run_ids": [str(uuid4()), str(uuid4())],
    }

    def mock_process_paid_fundings(session, batch_size):
        assert session is db
        assert batch_size == 10
        return expected

    monkeypatch.setattr(
        "app.api.routes.scheduler.process_paid_fundings",
        mock_process_paid_fundings,
    )

    response = await client.post(
        "/internal/scheduler/process-paid-fundings?batch_size=10",
        headers={"X-Scheduler-Secret": "test-secret"},
    )

    assert response.status_code == 200
    assert response.json() == expected


@pytest.mark.anyio
async def test_scheduler_rejects_batch_size_above_limit(
    client,
    db,
    monkeypatch,
):
    monkeypatch.setattr(
        "app.api.routes.scheduler.settings.SCHEDULER_SECRET",
        "test-secret",
    )

    response = await client.post(
        "/internal/scheduler/process-paid-fundings?batch_size=51",
        headers={"X-Scheduler-Secret": "test-secret"},
    )

    assert response.status_code == 422


def test_scheduler_continues_after_a_funding_fails(monkeypatch):
    db = MagicMock()
    first_id = uuid4()
    second_id = uuid4()
    first_run_id = uuid4()

    db.scalars.return_value.all.return_value = [first_id, second_id]

    def mock_run_split(funding_id, session):
        assert session is db

        if funding_id == first_id:
            raise ValueError("Invalid funding")

        return SimpleNamespace(id=first_run_id)

    monkeypatch.setattr(scheduler, "run_split", mock_run_split)

    result = scheduler.process_paid_fundings(db, batch_size=2)

    assert result == {
        "selected": 2,
        "processed": 1,
        "failed": 1,
        "split_run_ids": [str(first_run_id)],
    }
    db.rollback.assert_called_once()
