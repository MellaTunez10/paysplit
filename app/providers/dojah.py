import hashlib
import hmac
import re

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
        self.webhook_secret = settings.DOJAH_WEBHOOK_SECRET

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

    def verify_selfie(
        self,
        method: str,
        number: str,
        selfie_image: str,
    ) -> dict:
        endpoints = {
            "bvn": "/v1/kyc/bvn/verify",
            "nin": "/api/v1/kyc/nin/verify",
        }

        if method not in endpoints:
            raise ValueError("Unsupported identity verification method")

        if not number or not number.isdigit() or len(number) != 11:
            raise ValueError("Identity number must contain exactly 11 digits")

        if not selfie_image:
            raise ValueError("Selfie image is required")

        try:
            response = httpx.post(
                f"{self.base_url}{endpoints[method]}",
                json={
                    method: number,
                    "selfie_image": selfie_image,
                },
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
            raise DojahAPIError("Dojah response is missing verification data")

        return result

    def verify_webhook_signature(
        self,
        raw_body: bytes,
        signature: str | None,
    ) -> bool:
        if not signature or not re.fullmatch(r"[0-9a-fA-F]{64}", signature):
            return False
        if not self.webhook_secret.strip():
            return False
        expected = hmac.new(
            self.webhook_secret.encode("utf-8"),
            raw_body,
            hashlib.sha256,
        ).digest()

        try:
            received = bytes.fromhex(signature)
        except ValueError:
            return False

        return hmac.compare_digest(expected, received)


dojah = DojahProvider()
