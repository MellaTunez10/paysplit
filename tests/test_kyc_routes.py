from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import httpx
import pytest

from app.api.deps import get_current_user
from app.api.routes import kyc
from app.db.session import get_db
from app.main import app
from app.schemas.kyc import KYCVerificationResponse


@pytest.mark.anyio
async def test_kyc_endpoint_rejects_unauthenticated_request():
    app.dependency_overrides[get_db] = lambda: MagicMock()

    try:
        transport = httpx.ASGITransport(app=app)

        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://test",
        ) as client:
            response = await client.post(
                "/kyc/identity",
                json={
                    "method": "bvn",
                    "number": "22222222222",
                },
            )

        assert response.status_code == 401
        assert response.json()["detail"] == "Authentication required"

    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.anyio
async def test_kyc_endpoint_enforces_rate_limit(monkeypatch):
    app.dependency_overrides[get_db] = lambda: MagicMock()
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=uuid4())

    monkeypatch.setattr(
        kyc,
        "verify_identity",
        lambda **kwargs: KYCVerificationResponse(
            id=uuid4(),
            method="bvn",
            status="pending",
            id_last4="2222",
        ),
    )

    try:
        transport = httpx.ASGITransport(
            app=app,
            client=("198.51.100.10", 12345),
        )

        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://test",
        ) as client:
            responses = []

            for _ in range(6):
                response = await client.post(
                    "/kyc/identity",
                    json={
                        "method": "bvn",
                        "number": "22222222222",
                    },
                )
                responses.append(response)

        assert all(response.status_code == 200 for response in responses[:5])
        assert responses[5].status_code == 429

    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def anyio_backend():
    return "asyncio"
