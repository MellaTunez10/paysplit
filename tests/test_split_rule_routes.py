from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import httpx
import pytest

from app.api.deps import get_current_user
from app.api.routes import split_rules
from app.core.limiter import limiter
from app.db.session import get_db
from app.main import app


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
async def test_create_split_rule_requires_authentication(client):
    response = await client.post(
        "/split-rules",
        json={
            "beneficiary_id": str(uuid4()),
            "method": "fixed",
            "value": 500_000,
        },
    )

    assert response.status_code == 401


@pytest.mark.anyio
@pytest.mark.parametrize(
    "payload",
    [
        {"method": "fixed", "value": 500_000},
        {"beneficiary_id": str(uuid4()), "method": "invalid", "value": 500_000},
        {"beneficiary_id": str(uuid4()), "method": "fixed", "value": 0},
        {"beneficiary_id": str(uuid4()), "method": "percentage", "value": 10_001},
        {
            "beneficiary_id": str(uuid4()),
            "method": "fixed",
            "value": 500_000,
            "priority": -1,
        },
    ],
)
async def test_create_split_rule_rejects_invalid_request(
    client,
    authenticated_user,
    payload,
):
    response = await client.post("/split-rules", json=payload)

    assert response.status_code == 422


@pytest.mark.anyio
async def test_create_split_rule_successfully(
    client,
    authenticated_user,
    monkeypatch,
):
    rule_id = uuid4()
    beneficiary_id = uuid4()

    expected = {
        "id": str(rule_id),
        "beneficiary_id": str(beneficiary_id),
        "method": "fixed",
        "value": 500_000,
        "priority": 1,
        "is_active": True,
        "created_at": "2026-12-10T10:00:00Z",
        "updated_at": "2026-12-10T10:00:00Z",
    }

    def mock_create_split_rule(**kwargs):
        assert kwargs["user_id"] == authenticated_user
        assert kwargs["beneficiary_id"] == beneficiary_id
        assert kwargs["method"] == "fixed"
        assert kwargs["value"] == 500_000
        assert kwargs["priority"] == 1
        return expected

    monkeypatch.setattr(
        split_rules,
        "create_split_rule",
        mock_create_split_rule,
    )

    response = await client.post(
        "/split-rules",
        json={
            "beneficiary_id": str(beneficiary_id),
            "method": "fixed",
            "value": 500_000,
            "priority": 1,
        },
    )

    assert response.status_code == 201
    assert response.json() == expected


@pytest.mark.anyio
async def test_create_split_rule_maps_value_error(
    client,
    authenticated_user,
    monkeypatch,
):
    def mock_create_split_rule(**kwargs):
        raise ValueError("Active beneficiary not found")

    monkeypatch.setattr(
        split_rules,
        "create_split_rule",
        mock_create_split_rule,
    )

    response = await client.post(
        "/split-rules",
        json={
            "beneficiary_id": str(uuid4()),
            "method": "fixed",
            "value": 500_000,
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Active beneficiary not found"


@pytest.mark.anyio
async def test_list_split_rules_requires_authentication(client):
    response = await client.get("/split-rules")

    assert response.status_code == 401


@pytest.mark.anyio
async def test_list_split_rules_returns_users_rules(
    client,
    authenticated_user,
    monkeypatch,
):
    expected = [
        {
            "id": str(uuid4()),
            "beneficiary_id": str(uuid4()),
            "method": "percentage",
            "value": 2_500,
            "priority": 0,
            "is_active": True,
            "created_at": "2026-12-10T10:00:00Z",
            "updated_at": "2026-12-10T10:00:00Z",
        }
    ]

    def mock_get_user_split_rules(**kwargs):
        assert kwargs["user_id"] == authenticated_user
        return expected

    monkeypatch.setattr(
        split_rules,
        "get_user_split_rules",
        mock_get_user_split_rules,
    )

    response = await client.get("/split-rules")

    assert response.status_code == 200
    assert response.json() == expected


@pytest.mark.anyio
async def test_update_split_rule_successfully(
    client,
    authenticated_user,
    monkeypatch,
):
    rule_id = uuid4()
    beneficiary_id = uuid4()

    expected = {
        "id": str(rule_id),
        "beneficiary_id": str(beneficiary_id),
        "method": "percentage",
        "value": 3_000,
        "priority": 2,
        "is_active": True,
        "created_at": "2026-12-10T10:00:00Z",
        "updated_at": "2026-12-10T10:00:00Z",
    }

    def mock_update_split_rule(**kwargs):
        assert kwargs["user_id"] == authenticated_user
        assert kwargs["rule_id"] == rule_id
        assert kwargs["updates"] == {"value": 3_000, "priority": 2}
        return expected

    monkeypatch.setattr(
        split_rules,
        "update_split_rule",
        mock_update_split_rule,
    )

    response = await client.patch(
        f"/split-rules/{rule_id}",
        json={"value": 3_000, "priority": 2},
    )

    assert response.status_code == 200
    assert response.json() == expected


@pytest.mark.anyio
async def test_update_split_rule_rejects_invalid_uuid(
    client,
    authenticated_user,
):
    response = await client.patch(
        "/split-rules/not-a-uuid",
        json={"value": 3_000},
    )

    assert response.status_code == 422


@pytest.mark.anyio
async def test_update_split_rule_maps_value_error(
    client,
    authenticated_user,
    monkeypatch,
):
    def mock_update_split_rule(**kwargs):
        raise ValueError("Split rule not found")

    monkeypatch.setattr(
        split_rules,
        "update_split_rule",
        mock_update_split_rule,
    )

    response = await client.patch(
        f"/split-rules/{uuid4()}",
        json={"value": 600_000},
    )

    assert response.status_code == 400


@pytest.mark.anyio
async def test_delete_split_rule_successfully(
    client,
    authenticated_user,
    monkeypatch,
):
    rule_id = uuid4()

    def mock_delete_split_rule(**kwargs):
        assert kwargs["user_id"] == authenticated_user
        assert kwargs["rule_id"] == rule_id

    monkeypatch.setattr(
        split_rules,
        "delete_split_rule",
        mock_delete_split_rule,
    )

    response = await client.delete(f"/split-rules/{rule_id}")

    assert response.status_code == 204
    assert response.content == b""


@pytest.mark.anyio
async def test_delete_split_rule_maps_value_error(
    client,
    authenticated_user,
    monkeypatch,
):
    def mock_delete_split_rule(**kwargs):
        raise ValueError("Split rule not found")

    monkeypatch.setattr(
        split_rules,
        "delete_split_rule",
        mock_delete_split_rule,
    )

    response = await client.delete(f"/split-rules/{uuid4()}")

    assert response.status_code == 400


@pytest.mark.anyio
async def test_delete_split_rule_rejects_invalid_uuid(
    client,
    authenticated_user,
):
    response = await client.delete("/split-rules/not-a-uuid")

    assert response.status_code == 422
