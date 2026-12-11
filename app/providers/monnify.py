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

        if not settings.FRONTEND_URL.strip():
            raise MonnifyUnavailableError(
                "Wallet funding requires a configured frontend redirect URL."
            )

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

    def validate_bank_account(
        self,
        account_number: str,
        bank_code: str,
    ) -> dict:
        if (
            not isinstance(account_number, str)
            or len(account_number) != 10
            or not account_number.isdigit()
        ):
            raise ValueError("Account number must contain exactly 10 digits")

        if not isinstance(bank_code, str) or not bank_code.strip():
            raise ValueError("Bank code cannot be empty")

        access_token = self.get_access_token()

        try:
            response = httpx.get(
                f"{self.base_url}/api/v2/disbursements/account/validate",
                params={
                    "accountNumber": account_number,
                    "bankCode": bank_code,
                },
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                },
                timeout=15.0,
            )
            response.raise_for_status()

        except httpx.TimeoutException as exc:
            raise MonnifyTimeoutError("Monnify account validation timed out") from exc

        except httpx.HTTPStatusError as exc:
            raise MonnifyAPIError("Monnify account validation failed") from exc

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
            raise MonnifyAPIError("Monnify account validation was unsuccessful")

        required_fields = (
            "accountNumber",
            "accountName",
            "bankCode",
            "bankName",
        )

        if any(
            not isinstance(response_body.get(field), str)
            or not response_body[field].strip()
            for field in required_fields
        ):
            raise MonnifyAPIError(
                "Monnify response is missing account validation details"
            )

        if (
            response_body["accountNumber"] != account_number
            or response_body["bankCode"] != bank_code
        ):
            raise MonnifyAPIError(
                "Monnify returned mismatched account validation details"
            )

        return response_body

    def create_reserved_account(
        self,
        account_reference: str,
        account_name: str,
        customer_name: str,
        customer_email: str,
        identity_method: str,
        identity_number: str,
    ) -> dict:
        if not account_reference.strip():
            raise ValueError("Account reference cannot be empty")

        if not account_name.strip():
            raise ValueError("Account name cannot be empty")

        if not customer_name.strip():
            raise ValueError("Customer name cannot be empty")

        if not customer_email.strip():
            raise ValueError("Customer email cannot be empty")

        if identity_method not in ("bvn", "nin"):
            raise ValueError("Identity method must be bvn or nin")

        if len(identity_number) != 11 or not identity_number.isdigit():
            raise ValueError("Identity number must contain exactly 11 digits")

        access_token = self.get_access_token()

        payload = {
            "accountReference": account_reference,
            "accountName": account_name,
            "currencyCode": "NGN",
            "contractCode": settings.MONNIFY_CONTRACT_CODE,
            "customerEmail": customer_email,
            "customerName": customer_name,
            identity_method: identity_number,
            "getAllAvailableBanks": True,
        }

        try:
            response = httpx.post(
                f"{self.base_url}/api/v2/bank-transfer/reserved-accounts",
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
                "Monnify reserved account creation timed out"
            ) from exc

        except httpx.HTTPStatusError as exc:
            raise MonnifyAPIError("Monnify reserved account creation failed") from exc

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
            raise MonnifyAPIError("Monnify reserved account creation was unsuccessful")

        required_fields = (
            "accountReference",
            "reservationReference",
            "status",
        )

        if any(
            not isinstance(response_body.get(field), str) or not response_body[field]
            for field in required_fields
        ):
            raise MonnifyAPIError(
                "Monnify response is missing reserved account details"
            )

        accounts = response_body.get("accounts")

        if not isinstance(accounts, list) or not accounts:
            raise MonnifyAPIError("Monnify response contains no reserved bank accounts")

        for account in accounts:
            if not isinstance(account, dict) or any(
                not isinstance(account.get(field), str) or not account[field]
                for field in ("bankCode", "bankName", "accountNumber", "accountName")
            ):
                raise MonnifyAPIError(
                    "Monnify response contains invalid bank account details"
                )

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

    def _disbursement_request(
        self,
        method: str,
        endpoint: str,
        *,
        payload: dict | None = None,
        params: dict | None = None,
    ) -> dict:
        access_token = self.get_access_token()

        try:
            response = httpx.request(
                method,
                f"{self.base_url}{endpoint}",
                json=payload,
                params=params,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                },
                timeout=15.0,
            )
            response.raise_for_status()

        except httpx.TimeoutException as exc:
            raise MonnifyTimeoutError("Monnify disbursement request timed out") from exc

        except httpx.HTTPStatusError as exc:
            raise MonnifyAPIError("Monnify disbursement request failed") from exc

        except httpx.RequestError as exc:
            raise MonnifyUnavailableError("Unable to connect to Monnify") from exc

        try:
            result = response.json()
        except ValueError as exc:
            raise MonnifyAPIError("Monnify returned invalid disbursement JSON") from exc

        if not isinstance(result, dict):
            raise MonnifyAPIError("Monnify returned an invalid disbursement response")

        response_body = result.get("responseBody")

        if result.get("requestSuccessful") is not True or not isinstance(
            response_body, dict
        ):
            raise MonnifyAPIError("Monnify disbursement request was unsuccessful")

        return response_body

    def initiate_transfer(
        self,
        amount_kobo: int,
        reference: str,
        narration: str,
        destination_account_number: str,
        destination_account_name: str,
        destination_bank_code: str,
        source_account_number: str | None = None,
    ) -> dict:
        if (
            isinstance(amount_kobo, bool)
            or not isinstance(amount_kobo, int)
            or amount_kobo <= 0
        ):
            raise ValueError("Amount must be a positive integer in kobo")

        if not all(
            isinstance(value, str) and value.strip()
            for value in (
                reference,
                narration,
                destination_account_name,
                destination_bank_code,
            )
        ):
            raise ValueError("Transfer details cannot be empty")

        if (
            not isinstance(destination_account_number, str)
            or len(destination_account_number) != 10
            or not destination_account_number.isdigit()
        ):
            raise ValueError("Destination account number must contain 10 digits")

        if source_account_number is not None and (
            not isinstance(source_account_number, str)
            or not source_account_number.strip()
        ):
            raise ValueError("Source account number cannot be empty")

        payload = {
            "amount": amount_kobo / 100,
            "reference": reference,
            "narration": narration,
            "destinationBankCode": destination_bank_code,
            "destinationAccountNumber": destination_account_number,
            "destinationAccountName": destination_account_name,
            "currency": "NGN",
            "async": True,
        }

        if source_account_number is not None:
            payload["sourceAccountNumber"] = source_account_number

        response_body = self._disbursement_request(
            "POST",
            "/api/v2/disbursements/single",
            payload=payload,
        )

        if (
            response_body.get("reference") != reference
            or not isinstance(response_body.get("status"), str)
            or not response_body["status"]
        ):
            raise MonnifyAPIError("Monnify response contains invalid transfer details")

        return response_body

    def get_transfer_status(self, reference: str) -> dict:
        if not isinstance(reference, str) or not reference.strip():
            raise ValueError("Transfer reference cannot be empty")

        response_body = self._disbursement_request(
            "GET",
            "/api/v2/disbursements/single/summary",
            params={"reference": reference},
        )

        if (
            response_body.get("reference") != reference
            or not isinstance(response_body.get("status"), str)
            or not response_body["status"]
        ):
            raise MonnifyAPIError(
                "Monnify response contains invalid transfer status details"
            )

        return response_body

    def authorize_transfer(
        self,
        reference: str,
        authorization_code: str,
    ) -> dict:
        if not isinstance(reference, str) or not reference.strip():
            raise ValueError("Transfer reference cannot be empty")

        if not isinstance(authorization_code, str) or not authorization_code.strip():
            raise ValueError("Authorization code cannot be empty")

        response_body = self._disbursement_request(
            "POST",
            "/api/v2/disbursements/single/validate-otp",
            payload={
                "reference": reference,
                "authorizationCode": authorization_code,
            },
        )

        if (
            response_body.get("reference") != reference
            or not isinstance(response_body.get("status"), str)
            or not response_body["status"]
        ):
            raise MonnifyAPIError(
                "Monnify response contains invalid authorization details"
            )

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
