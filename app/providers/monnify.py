import hashlib
import hmac

import httpx

from app.core.config import settings


class MonnifyError(Exception):
    """Base exception for Monnify provider errors."""


class MonnifyTimeoutError(MonnifyError):
    """Monnify request timed out."""


class MonnifyUnavailableError(MonnifyError):
    """Monnify could not be reached."""


class MonnifyAPIError(MonnifyError):
    """Monnify returned an unsuccessful or invalid response."""


class MonnifyProvider:
    def __init__(self) -> None:
        self.base_url = settings.MONNIFY_BASE_URL.rstrip("/")
        self.auth = httpx.BasicAuth(
            settings.MONNIFY_API_KEY,
            settings.MONNIFY_SECRET_KEY,
        )

    def get_access_token(self) -> str:
        try:
            response = httpx.post(
                f"{self.base_url}/api/v1/auth/login",
                auth=self.auth,
                headers={"Accept": "application/json"},
                timeout=15.0,
            )
            response.raise_for_status()

        except httpx.TimeoutException as exc:
            raise MonnifyTimeoutError(
                "Monnify authentication request timed out"
            ) from exc

        except httpx.HTTPStatusError as exc:
            raise MonnifyAPIError("Monnify authentication failed") from exc

        except httpx.RequestError as exc:
            raise MonnifyUnavailableError("Unable to connect to Monnify") from exc

        try:
            result = response.json()
        except ValueError as exc:
            raise MonnifyAPIError("Monnify returned invalid JSON") from exc

        if not isinstance(result, dict):
            raise MonnifyAPIError("Monnify returned an invalid response structure")

        response_body = result.get("responseBody")

        if result.get("requestSuccessful") is not True or not isinstance(
            response_body, dict
        ):
            raise MonnifyAPIError("Monnify authentication was unsuccessful")

        access_token = response_body.get("accessToken")

        if not isinstance(access_token, str) or not access_token:
            raise MonnifyAPIError("Monnify response is missing the access token")

        return access_token

    def initialize_transaction(
        self,
        amount_kobo: int,
        customer_name: str,
        customer_email: str,
        payment_reference: str,
    ) -> dict:
        if (
            isinstance(amount_kobo, bool)
            or not isinstance(amount_kobo, int)
            or amount_kobo <= 0
        ):
            raise ValueError("Amount must be a positive integer in kobo")

        if not customer_name.strip():
            raise ValueError("Customer name cannot be empty")

        if not customer_email.strip():
            raise ValueError("Customer email cannot be empty")

        if not payment_reference.strip():
            raise ValueError("Payment reference cannot be empty")

        access_token = self.get_access_token()

        payload = {
            "amount": amount_kobo / 100,
            "customerName": customer_name,
            "customerEmail": customer_email,
            "paymentReference": payment_reference,
            "paymentDescription": "PaySplit wallet funding",
            "currencyCode": "NGN",
            "contractCode": settings.MONNIFY_CONTRACT_CODE,
            "redirectUrl": (
                f"{settings.FRONTEND_URL.rstrip('/')}/wallet/funding/callback"
            ),
            "paymentMethods": ["CARD", "ACCOUNT_TRANSFER"],
        }

        try:
            response = httpx.post(
                f"{self.base_url}/api/v1/merchant/transactions/init-transaction",
                json=payload,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                },
                timeout=15.0,
            )
            response.raise_for_status()

        except httpx.TimeoutException as exc:
            raise MonnifyTimeoutError(
                "Monnify transaction initialization timed out"
            ) from exc

        except httpx.HTTPStatusError as exc:
            raise MonnifyAPIError("Monnify transaction initialization failed") from exc

        except httpx.RequestError as exc:
            raise MonnifyUnavailableError("Unable to connect to Monnify") from exc

        try:
            result = response.json()
        except ValueError as exc:
            raise MonnifyAPIError("Monnify returned invalid JSON") from exc

        if not isinstance(result, dict):
            raise MonnifyAPIError("Monnify returned an invalid response structure")

        response_body = result.get("responseBody")

        if result.get("requestSuccessful") is not True or not isinstance(
            response_body, dict
        ):
            raise MonnifyAPIError("Monnify transaction initialization was unsuccessful")

        required_fields = (
            "transactionReference",
            "paymentReference",
            "checkoutUrl",
        )

        if any(
            not isinstance(response_body.get(field), str) or not response_body[field]
            for field in required_fields
        ):
            raise MonnifyAPIError("Monnify response is missing transaction details")

        return response_body

    def verify_transaction(self, payment_reference: str) -> dict:
        if not payment_reference.strip():
            raise ValueError("Payment reference cannot be empty")

        access_token = self.get_access_token()

        try:
            response = httpx.get(
                f"{self.base_url}/api/v2/merchant/transactions/query",
                params={"paymentReference": payment_reference},
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                },
                timeout=15.0,
            )
            response.raise_for_status()

        except httpx.TimeoutException as exc:
            raise MonnifyTimeoutError(
                "Monnify transaction verification timed out"
            ) from exc

        except httpx.HTTPStatusError as exc:
            raise MonnifyAPIError("Monnify transaction verification failed") from exc

        except httpx.RequestError as exc:
            raise MonnifyUnavailableError("Unable to connect to Monnify") from exc

        try:
            result = response.json()
        except ValueError as exc:
            raise MonnifyAPIError("Monnify returned invalid JSON") from exc

        if not isinstance(result, dict):
            raise MonnifyAPIError("Monnify returned an invalid response structure")

        response_body = result.get("responseBody")

        if result.get("requestSuccessful") is not True or not isinstance(
            response_body, dict
        ):
            raise MonnifyAPIError("Monnify transaction verification was unsuccessful")

        required_fields = (
            "transactionReference",
            "paymentReference",
            "paymentStatus",
        )

        if any(
            not isinstance(response_body.get(field), str) or not response_body[field]
            for field in required_fields
        ):
            raise MonnifyAPIError("Monnify response is missing transaction details")

        if response_body["paymentReference"] != payment_reference:
            raise MonnifyAPIError("Monnify returned a mismatched payment reference")

        amount_paid = response_body.get("amountPaid")

        if isinstance(amount_paid, bool) or not isinstance(
            amount_paid, (str, int, float)
        ):
            raise MonnifyAPIError("Monnify response contains an invalid payment amount")

        return response_body

    def verify_webhook_signature(
        self,
        payload: bytes,
        signature: str,
    ) -> bool:
        if not signature:
            return False

        expected_signature = hmac.new(
            settings.MONNIFY_SECRET_KEY.encode("utf-8"),
            payload,
            hashlib.sha512,
        ).hexdigest()

        return hmac.compare_digest(
            expected_signature,
            signature.strip().lower(),
        )


monnify = MonnifyProvider()
