import httpx

from app.core.config import settings


class DojahProvider:
    def __init__(self) -> None:
        self.base_url = settings.DOJAH_BASE_URL.rstrip("/")
        self.headers = {
            "AppId": settings.DOJAH_APP_ID,
            "Authorization": settings.DOJAH_PRIVATE_KEY,
            "Accept": "application/json",
        }

    def verify_identity(self, method: str, number: str) -> dict:
        endpoints = {
            "bvn": "/api/v1/kyc/bvn",
            "nin": "/api/v1/kyc/nin",
        }

        if method not in endpoints:
            raise ValueError("Unsupported identity verification method")

        response = httpx.get(
            f"{self.base_url}{endpoints[method]}",
            params={method: number},
            headers=self.headers,
            timeout=15.0,
        )
        response.raise_for_status()
        return response.json()


dojah = DojahProvider()
