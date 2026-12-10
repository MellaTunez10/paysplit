import httpx

from app.core.config import settings


class DojahError(Exception):
    """Base exception for Dojah provider errors."""


class DojahTimeoutError(DojahError):
    """Dojah request timed out."""


class DojahUnavailableError(DojahError):
    """Dojah could not be reached."""


class DojahAPIError(DojahError):
    """Dojah returned an unsuccessful or invalid response."""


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

        try:
            response = httpx.get(
                f"{self.base_url}{endpoints[method]}",
                params={method: number},
                headers=self.headers,
                timeout=15.0,
            )
            response.raise_for_status()

        except httpx.TimeoutException as exc:
            raise DojahTimeoutError("Dojah request timed out") from exc

        except httpx.HTTPStatusError as exc:
            raise DojahAPIError("Dojah returned an unsuccessful response") from exc

        except httpx.RequestError as exc:
            raise DojahUnavailableError("Unable to connect to Dojah") from exc

        try:
            result = response.json()
        except ValueError as exc:
            raise DojahAPIError("Dojah returned an invalid JSON response") from exc

        if not isinstance(result, dict):
            raise DojahAPIError("Dojah returned an invalid response structure")

        if not isinstance(result.get("entity"), dict):
            raise DojahAPIError("Dojah response is missing identity data")

        return result


dojah = DojahProvider()
