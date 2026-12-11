import hashlib
import hmac
from unittest.mock import patch

import httpx
import pytest

from app.providers.monnify import (
    MonnifyAPIError,
    MonnifyProvider,
    MonnifyTimeoutError,
    MonnifyUnavailableError,
)


@pytest.fixture
def provider():
    return MonnifyProvider()


@patch("app.providers.monnify.httpx.post")
def test_authentication_succeeds(mock_post, provider):
    expected_token = "test_access_token"

    mock_post.return_value = httpx.Response(
        200,
        json={
            "requestSuccessful": True,
            "responseBody": {
                "accessToken": expected_token,
            },
        },
        request=httpx.Request(
            "POST",
            "https://sandbox.monnify.com/api/v1/auth/login",
        ),
    )

    result = provider.get_access_token()

    assert result == expected_token
    assert mock_post.call_args.args[0].endswith("/api/v1/auth/login")
    assert isinstance(mock_post.call_args.kwargs["auth"], httpx.BasicAuth)
    assert mock_post.call_args.kwargs["timeout"] == 15.0


@patch("app.providers.monnify.httpx.post")
def test_authentication_timeout(mock_post, provider):
    mock_post.side_effect = httpx.TimeoutException("Request timed out")

    with pytest.raises(MonnifyTimeoutError):
        provider.get_access_token()


@patch("app.providers.monnify.httpx.post")
def test_connection_failure(mock_post, provider):
    request = httpx.Request(
        "POST",
        "https://sandbox.monnify.com/api/v1/auth/login",
    )

    mock_post.side_effect = httpx.RequestError(
        "Connection failed",
        request=request,
    )

    with pytest.raises(MonnifyUnavailableError):
        provider.get_access_token()


@patch("app.providers.monnify.httpx.post")
def test_unsuccessful_http_response(mock_post, provider):
    mock_post.return_value = httpx.Response(
        401,
        request=httpx.Request(
            "POST",
            "https://sandbox.monnify.com/api/v1/auth/login",
        ),
    )

    with pytest.raises(MonnifyAPIError):
        provider.get_access_token()


@patch("app.providers.monnify.httpx.post")
def test_invalid_json_response(mock_post, provider):
    mock_post.return_value = httpx.Response(
        200,
        content=b"not valid json",
        request=httpx.Request(
            "POST",
            "https://sandbox.monnify.com/api/v1/auth/login",
        ),
    )

    with pytest.raises(MonnifyAPIError):
        provider.get_access_token()


@pytest.mark.parametrize(
    "response_data",
    [
        {},
        {"requestSuccessful": False},
        {"requestSuccessful": True},
        {
            "requestSuccessful": True,
            "responseBody": {},
        },
        {
            "requestSuccessful": True,
            "responseBody": {"accessToken": ""},
        },
        {
            "requestSuccessful": True,
            "responseBody": {"accessToken": None},
        },
    ],
)
@patch("app.providers.monnify.httpx.post")
def test_malformed_authentication_response(
    mock_post,
    provider,
    response_data,
):
    mock_post.return_value = httpx.Response(
        200,
        json=response_data,
        request=httpx.Request(
            "POST",
            "https://sandbox.monnify.com/api/v1/auth/login",
        ),
    )

    with pytest.raises(MonnifyAPIError):
        provider.get_access_token()


@patch("app.providers.monnify.httpx.post")
def test_transaction_initialization_succeeds(mock_post, provider):
    expected = {
        "transactionReference": "MNFY|123456",
        "paymentReference": "PS-FUND-123456",
        "checkoutUrl": "https://checkout.monnify.com/example",
    }

    with patch.object(
        provider,
        "get_access_token",
        return_value="test_access_token",
    ):
        mock_post.return_value = httpx.Response(
            200,
            json={
                "requestSuccessful": True,
                "responseBody": expected,
            },
            request=httpx.Request(
                "POST",
                "https://sandbox.monnify.com/api/v1/merchant/transactions/init-transaction",
            ),
        )

        result = provider.initialize_transaction(
            amount_kobo=500000,
            customer_name="Test User",
            customer_email="test@example.com",
            payment_reference="PS-FUND-123456",
        )

    assert result == expected

    payload = mock_post.call_args.kwargs["json"]

    assert payload["amount"] == 5000.0
    assert payload["currencyCode"] == "NGN"
    assert payload["contractCode"]
    assert payload["customerEmail"] == "test@example.com"
    assert payload["paymentReference"] == "PS-FUND-123456"
    assert payload["redirectUrl"].endswith("/wallet/funding/callback")

    headers = mock_post.call_args.kwargs["headers"]
    assert headers["Authorization"] == "Bearer test_access_token"


@pytest.mark.parametrize(
    "amount",
    [0, -100, True, 1.5],
)
def test_transaction_initialization_rejects_invalid_amount(
    provider,
    amount,
):
    with pytest.raises(ValueError):
        provider.initialize_transaction(
            amount_kobo=amount,
            customer_name="Test User",
            customer_email="test@example.com",
            payment_reference="PS-FUND-123456",
        )


@pytest.mark.parametrize(
    "customer_name, customer_email, payment_reference",
    [
        ("", "test@example.com", "PS-123"),
        ("Test User", "", "PS-123"),
        ("Test User", "test@example.com", ""),
    ],
)
def test_transaction_initialization_rejects_empty_fields(
    provider,
    customer_name,
    customer_email,
    payment_reference,
):
    with pytest.raises(ValueError):
        provider.initialize_transaction(
            amount_kobo=500000,
            customer_name=customer_name,
            customer_email=customer_email,
            payment_reference=payment_reference,
        )


@patch("app.providers.monnify.httpx.post")
def test_transaction_initialization_timeout(mock_post, provider):
    with patch.object(
        provider,
        "get_access_token",
        return_value="test_access_token",
    ):
        mock_post.side_effect = httpx.TimeoutException("Request timed out")

        with pytest.raises(MonnifyTimeoutError):
            provider.initialize_transaction(
                amount_kobo=500000,
                customer_name="Test User",
                customer_email="test@example.com",
                payment_reference="PS-123",
            )


@patch("app.providers.monnify.httpx.post")
def test_transaction_initialization_connection_failure(
    mock_post,
    provider,
):
    request = httpx.Request(
        "POST",
        "https://sandbox.monnify.com",
    )

    with patch.object(
        provider,
        "get_access_token",
        return_value="test_access_token",
    ):
        mock_post.side_effect = httpx.RequestError(
            "Connection failed",
            request=request,
        )

        with pytest.raises(MonnifyUnavailableError):
            provider.initialize_transaction(
                amount_kobo=500000,
                customer_name="Test User",
                customer_email="test@example.com",
                payment_reference="PS-123",
            )


@patch("app.providers.monnify.httpx.post")
def test_transaction_initialization_http_error(
    mock_post,
    provider,
):
    with patch.object(
        provider,
        "get_access_token",
        return_value="test_access_token",
    ):
        mock_post.return_value = httpx.Response(
            500,
            request=httpx.Request(
                "POST",
                "https://sandbox.monnify.com",
            ),
        )

        with pytest.raises(MonnifyAPIError):
            provider.initialize_transaction(
                amount_kobo=500000,
                customer_name="Test User",
                customer_email="test@example.com",
                payment_reference="PS-123",
            )


@pytest.mark.parametrize(
    "response_data",
    [
        {},
        {"requestSuccessful": False},
        {"requestSuccessful": True},
        {
            "requestSuccessful": True,
            "responseBody": {},
        },
        {
            "requestSuccessful": True,
            "responseBody": {
                "transactionReference": "TX-123",
                "paymentReference": "PS-123",
            },
        },
    ],
)
@patch("app.providers.monnify.httpx.post")
def test_transaction_initialization_rejects_malformed_response(
    mock_post,
    provider,
    response_data,
):
    with patch.object(
        provider,
        "get_access_token",
        return_value="test_access_token",
    ):
        mock_post.return_value = httpx.Response(
            200,
            json=response_data,
            request=httpx.Request(
                "POST",
                "https://sandbox.monnify.com",
            ),
        )

        with pytest.raises(MonnifyAPIError):
            provider.initialize_transaction(
                amount_kobo=500000,
                customer_name="Test User",
                customer_email="test@example.com",
                payment_reference="PS-123",
            )


@patch("app.providers.monnify.httpx.get")
def test_transaction_verification_succeeds(mock_get, provider):
    expected = {
        "transactionReference": "MNFY|123456",
        "paymentReference": "PS-FUND-123456",
        "paymentStatus": "PAID",
        "amountPaid": 5000.00,
    }

    with patch.object(
        provider,
        "get_access_token",
        return_value="test_access_token",
    ):
        mock_get.return_value = httpx.Response(
            200,
            json={
                "requestSuccessful": True,
                "responseBody": expected,
            },
            request=httpx.Request(
                "GET",
                "https://sandbox.monnify.com/api/v2/merchant/transactions/query",
            ),
        )

        result = provider.verify_transaction("PS-FUND-123456")

    assert result == expected
    assert mock_get.call_args.kwargs["params"] == {"paymentReference": "PS-FUND-123456"}
    assert mock_get.call_args.kwargs["headers"]["Authorization"] == (
        "Bearer test_access_token"
    )


def test_transaction_verification_rejects_empty_reference(provider):
    with pytest.raises(ValueError):
        provider.verify_transaction("")


@patch("app.providers.monnify.httpx.get")
def test_transaction_verification_timeout(mock_get, provider):
    with patch.object(
        provider,
        "get_access_token",
        return_value="test_access_token",
    ):
        mock_get.side_effect = httpx.TimeoutException("Request timed out")

        with pytest.raises(MonnifyTimeoutError):
            provider.verify_transaction("PS-123")


@patch("app.providers.monnify.httpx.get")
def test_transaction_verification_connection_failure(
    mock_get,
    provider,
):
    request = httpx.Request(
        "GET",
        "https://sandbox.monnify.com",
    )

    with patch.object(
        provider,
        "get_access_token",
        return_value="test_access_token",
    ):
        mock_get.side_effect = httpx.RequestError(
            "Connection failed",
            request=request,
        )

        with pytest.raises(MonnifyUnavailableError):
            provider.verify_transaction("PS-123")


@patch("app.providers.monnify.httpx.get")
def test_transaction_verification_http_error(mock_get, provider):
    with patch.object(
        provider,
        "get_access_token",
        return_value="test_access_token",
    ):
        mock_get.return_value = httpx.Response(
            500,
            request=httpx.Request(
                "GET",
                "https://sandbox.monnify.com",
            ),
        )

        with pytest.raises(MonnifyAPIError):
            provider.verify_transaction("PS-123")


@pytest.mark.parametrize(
    "response_data",
    [
        {},
        {"requestSuccessful": False},
        {"requestSuccessful": True},
        {
            "requestSuccessful": True,
            "responseBody": {},
        },
        {
            "requestSuccessful": True,
            "responseBody": {
                "transactionReference": "TX-123",
                "paymentReference": "PS-123",
            },
        },
        {
            "requestSuccessful": True,
            "responseBody": {
                "transactionReference": "TX-123",
                "paymentReference": "PS-123",
                "paymentStatus": "PAID",
                "amountPaid": None,
            },
        },
    ],
)
@patch("app.providers.monnify.httpx.get")
def test_transaction_verification_rejects_malformed_response(
    mock_get,
    provider,
    response_data,
):
    with patch.object(
        provider,
        "get_access_token",
        return_value="test_access_token",
    ):
        mock_get.return_value = httpx.Response(
            200,
            json=response_data,
            request=httpx.Request(
                "GET",
                "https://sandbox.monnify.com",
            ),
        )

        with pytest.raises(MonnifyAPIError):
            provider.verify_transaction("PS-123")


@patch("app.providers.monnify.httpx.get")
def test_transaction_verification_rejects_mismatched_reference(
    mock_get,
    provider,
):
    with patch.object(
        provider,
        "get_access_token",
        return_value="test_access_token",
    ):
        mock_get.return_value = httpx.Response(
            200,
            json={
                "requestSuccessful": True,
                "responseBody": {
                    "transactionReference": "TX-123",
                    "paymentReference": "PS-OTHER",
                    "paymentStatus": "PAID",
                    "amountPaid": 5000.00,
                },
            },
            request=httpx.Request(
                "GET",
                "https://sandbox.monnify.com",
            ),
        )

        with pytest.raises(MonnifyAPIError):
            provider.verify_transaction("PS-123")


def test_webhook_signature_verification_succeeds(provider):
    payload = b'{"eventType":"SUCCESSFUL_TRANSACTION"}'
    secret = "test_monnify_secret"

    signature = hmac.new(
        secret.encode(),
        payload,
        hashlib.sha512,
    ).hexdigest()

    with patch(
        "app.providers.monnify.settings.MONNIFY_SECRET_KEY",
        secret,
    ):
        assert provider.verify_webhook_signature(payload, signature)


def test_webhook_signature_verification_accepts_uppercase(provider):
    payload = b'{"eventType":"SUCCESSFUL_TRANSACTION"}'
    secret = "test_monnify_secret"

    signature = (
        hmac.new(
            secret.encode(),
            payload,
            hashlib.sha512,
        )
        .hexdigest()
        .upper()
    )

    with patch(
        "app.providers.monnify.settings.MONNIFY_SECRET_KEY",
        secret,
    ):
        assert provider.verify_webhook_signature(payload, signature)


def test_webhook_signature_verification_rejects_invalid_signature(
    provider,
):
    payload = b'{"eventType":"SUCCESSFUL_TRANSACTION"}'

    with patch(
        "app.providers.monnify.settings.MONNIFY_SECRET_KEY",
        "test_monnify_secret",
    ):
        assert not provider.verify_webhook_signature(
            payload,
            "invalid_signature",
        )


def test_webhook_signature_verification_rejects_tampered_payload(
    provider,
):
    original_payload = b'{"amount":5000}'
    tampered_payload = b'{"amount":1000}'
    secret = "test_monnify_secret"

    signature = hmac.new(
        secret.encode(),
        original_payload,
        hashlib.sha512,
    ).hexdigest()

    with patch(
        "app.providers.monnify.settings.MONNIFY_SECRET_KEY",
        secret,
    ):
        assert not provider.verify_webhook_signature(
            tampered_payload,
            signature,
        )


def test_webhook_signature_verification_rejects_empty_signature(
    provider,
):
    with patch(
        "app.providers.monnify.settings.MONNIFY_SECRET_KEY",
        "test_monnify_secret",
    ):
        assert not provider.verify_webhook_signature(
            b'{"eventType":"SUCCESSFUL_TRANSACTION"}',
            "",
        )


def reserved_account_response():
    return {
        "requestSuccessful": True,
        "responseBody": {
            "accountReference": "PAYSPLIT-USER-001",
            "reservationReference": "RES-001",
            "status": "ACTIVE",
            "accounts": [
                {
                    "bankCode": "058",
                    "bankName": "GTBank",
                    "accountNumber": "0123456789",
                    "accountName": "Test Customer",
                }
            ],
        },
    }


def test_create_reserved_account_success(provider):
    mock_response = httpx.Response(
        200,
        json=reserved_account_response(),
        request=httpx.Request("POST", "https://sandbox.monnify.com"),
    )

    with (
        patch.object(provider, "get_access_token", return_value="test-token"),
        patch(
            "app.providers.monnify.httpx.post",
            return_value=mock_response,
        ) as mock_post,
    ):
        result = provider.create_reserved_account(
            account_reference="PAYSPLIT-USER-001",
            account_name="PaySplit Customer",
            customer_name="Test Customer",
            customer_email="test@example.com",
            identity_method="bvn",
            identity_number="22222222222",
        )

    assert result["reservationReference"] == "RES-001"
    assert result["accounts"][0]["accountNumber"] == "0123456789"

    args, kwargs = mock_post.call_args
    assert args[0].endswith("/api/v2/bank-transfer/reserved-accounts")
    assert kwargs["headers"]["Authorization"] == "Bearer test-token"
    assert kwargs["json"]["bvn"] == "22222222222"
    assert kwargs["json"]["currencyCode"] == "NGN"
    assert kwargs["json"]["getAllAvailableBanks"] is True


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("account_reference", ""),
        ("account_name", ""),
        ("customer_name", ""),
        ("customer_email", ""),
        ("identity_method", "passport"),
        ("identity_number", "123"),
        ("identity_number", "1234567890A"),
        ("identity_number", "123456789012"),
    ],
)
def test_create_reserved_account_rejects_invalid_input(
    provider,
    field,
    value,
):
    arguments = {
        "account_reference": "PAYSPLIT-USER-001",
        "account_name": "PaySplit Customer",
        "customer_name": "Test Customer",
        "customer_email": "test@example.com",
        "identity_method": "bvn",
        "identity_number": "22222222222",
    }
    arguments[field] = value

    with pytest.raises(ValueError):
        provider.create_reserved_account(**arguments)


def test_create_reserved_account_timeout(provider):
    with (
        patch.object(provider, "get_access_token", return_value="test-token"),
        patch(
            "app.providers.monnify.httpx.post",
            side_effect=httpx.TimeoutException("timeout"),
        ),
        pytest.raises(MonnifyTimeoutError),
    ):
        provider.create_reserved_account(
            "PAYSPLIT-USER-001",
            "PaySplit Customer",
            "Test Customer",
            "test@example.com",
            "bvn",
            "22222222222",
        )


def test_create_reserved_account_connection_error(provider):
    with (
        patch.object(provider, "get_access_token", return_value="test-token"),
        patch(
            "app.providers.monnify.httpx.post",
            side_effect=httpx.ConnectError("connection failed"),
        ),
        pytest.raises(MonnifyUnavailableError),
    ):
        provider.create_reserved_account(
            "PAYSPLIT-USER-001",
            "PaySplit Customer",
            "Test Customer",
            "test@example.com",
            "bvn",
            "22222222222",
        )


def test_create_reserved_account_http_error(provider):
    response = httpx.Response(
        400,
        request=httpx.Request("POST", "https://sandbox.monnify.com"),
    )

    with (
        patch.object(provider, "get_access_token", return_value="test-token"),
        patch(
            "app.providers.monnify.httpx.post",
            return_value=response,
        ),
        pytest.raises(MonnifyAPIError),
    ):
        provider.create_reserved_account(
            "PAYSPLIT-USER-001",
            "PaySplit Customer",
            "Test Customer",
            "test@example.com",
            "bvn",
            "22222222222",
        )


@pytest.mark.parametrize(
    "response_body",
    [
        None,
        {},
        {"accountReference": "PAYSPLIT-USER-001"},
        {
            "accountReference": "PAYSPLIT-USER-001",
            "reservationReference": "RES-001",
            "status": "ACTIVE",
            "accounts": [],
        },
        {
            "accountReference": "PAYSPLIT-USER-001",
            "reservationReference": "RES-001",
            "status": "ACTIVE",
            "accounts": [{"bankName": "GTBank"}],
        },
    ],
)
def test_create_reserved_account_rejects_invalid_response(
    provider,
    response_body,
):
    response_data = {
        "requestSuccessful": True,
        "responseBody": response_body,
    }
    mock_response = httpx.Response(
        200,
        json=response_data,
        request=httpx.Request("POST", "https://sandbox.monnify.com"),
    )

    with (
        patch.object(provider, "get_access_token", return_value="test-token"),
        patch(
            "app.providers.monnify.httpx.post",
            return_value=mock_response,
        ),
        pytest.raises(MonnifyAPIError),
    ):
        provider.create_reserved_account(
            "PAYSPLIT-USER-001",
            "PaySplit Customer",
            "Test Customer",
            "test@example.com",
            "bvn",
            "22222222222",
        )


def account_validation_response():
    return {
        "requestSuccessful": True,
        "responseBody": {
            "accountNumber": "0123456789",
            "accountName": "Test Customer",
            "bankCode": "058",
            "bankName": "GTBank",
        },
    }


@patch("app.providers.monnify.httpx.get")
def test_validate_bank_account_succeeds(mock_get, provider):
    with patch.object(
        provider,
        "get_access_token",
        return_value="test-token",
    ):
        mock_get.return_value = httpx.Response(
            200,
            json=account_validation_response(),
            request=httpx.Request(
                "GET",
                "https://sandbox.monnify.com/api/v2/disbursements/account/validate",
            ),
        )

        result = provider.validate_bank_account(
            account_number="0123456789",
            bank_code="058",
        )

    assert result["accountName"] == "Test Customer"

    args, kwargs = mock_get.call_args
    assert args[0].endswith("/api/v2/disbursements/account/validate")
    assert kwargs["params"] == {
        "accountNumber": "0123456789",
        "bankCode": "058",
    }
    assert kwargs["headers"]["Authorization"] == "Bearer test-token"
    assert kwargs["timeout"] == 15.0


@pytest.mark.parametrize(
    "account_number",
    [
        "",
        "123456789",
        "12345678901",
        "123456789A",
        "ABCDEFGHIJ",
    ],
)
def test_validate_bank_account_rejects_invalid_account_number(
    provider,
    account_number,
):
    with pytest.raises(ValueError):
        provider.validate_bank_account(account_number, "058")


@pytest.mark.parametrize("bank_code", ["", " ", None])
def test_validate_bank_account_rejects_invalid_bank_code(
    provider,
    bank_code,
):
    with pytest.raises(ValueError):
        provider.validate_bank_account("0123456789", bank_code)


def test_validate_bank_account_timeout(provider):
    with (
        patch.object(provider, "get_access_token", return_value="test-token"),
        patch(
            "app.providers.monnify.httpx.get",
            side_effect=httpx.TimeoutException("timeout"),
        ),
        pytest.raises(MonnifyTimeoutError),
    ):
        provider.validate_bank_account("0123456789", "058")


def test_validate_bank_account_connection_error(provider):
    with (
        patch.object(provider, "get_access_token", return_value="test-token"),
        patch(
            "app.providers.monnify.httpx.get",
            side_effect=httpx.ConnectError("connection failed"),
        ),
        pytest.raises(MonnifyUnavailableError),
    ):
        provider.validate_bank_account("0123456789", "058")


def test_validate_bank_account_http_error(provider):
    response = httpx.Response(
        400,
        request=httpx.Request(
            "GET",
            "https://sandbox.monnify.com/api/v2/disbursements/account/validate",
        ),
    )

    with (
        patch.object(provider, "get_access_token", return_value="test-token"),
        patch(
            "app.providers.monnify.httpx.get",
            return_value=response,
        ),
        pytest.raises(MonnifyAPIError),
    ):
        provider.validate_bank_account("0123456789", "058")


def test_validate_bank_account_invalid_json(provider):
    response = httpx.Response(
        200,
        content=b"not valid json",
        request=httpx.Request(
            "GET",
            "https://sandbox.monnify.com/api/v2/disbursements/account/validate",
        ),
    )

    with (
        patch.object(provider, "get_access_token", return_value="test-token"),
        patch(
            "app.providers.monnify.httpx.get",
            return_value=response,
        ),
        pytest.raises(MonnifyAPIError),
    ):
        provider.validate_bank_account("0123456789", "058")


@pytest.mark.parametrize(
    "response_data",
    [
        {},
        {"requestSuccessful": False},
        {"requestSuccessful": True},
        {
            "requestSuccessful": True,
            "responseBody": {},
        },
        {
            "requestSuccessful": True,
            "responseBody": {
                "accountNumber": "0123456789",
                "accountName": "",
                "bankCode": "058",
                "bankName": "GTBank",
            },
        },
    ],
)
def test_validate_bank_account_rejects_malformed_response(
    provider,
    response_data,
):
    response = httpx.Response(
        200,
        json=response_data,
        request=httpx.Request(
            "GET",
            "https://sandbox.monnify.com/api/v2/disbursements/account/validate",
        ),
    )

    with (
        patch.object(provider, "get_access_token", return_value="test-token"),
        patch(
            "app.providers.monnify.httpx.get",
            return_value=response,
        ),
        pytest.raises(MonnifyAPIError),
    ):
        provider.validate_bank_account("0123456789", "058")


@pytest.mark.parametrize(
    "field,value",
    [
        ("accountNumber", "9876543210"),
        ("bankCode", "011"),
    ],
)
def test_validate_bank_account_rejects_mismatched_details(
    provider,
    field,
    value,
):
    response_data = account_validation_response()
    response_data["responseBody"][field] = value

    response = httpx.Response(
        200,
        json=response_data,
        request=httpx.Request(
            "GET",
            "https://sandbox.monnify.com/api/v2/disbursements/account/validate",
        ),
    )

    with (
        patch.object(provider, "get_access_token", return_value="test-token"),
        patch(
            "app.providers.monnify.httpx.get",
            return_value=response,
        ),
        pytest.raises(MonnifyAPIError),
    ):
        provider.validate_bank_account("0123456789", "058")


def disbursement_response(reference="payout-ref-001", status="PENDING"):
    return {
        "requestSuccessful": True,
        "responseBody": {
            "reference": reference,
            "status": status,
            "transactionReference": "MNFY-TRANSACTION-001",
        },
    }


def test_initiate_transfer_succeeds(provider):
    response = httpx.Response(
        200,
        json=disbursement_response(),
        request=httpx.Request(
            "POST",
            "https://sandbox.monnify.com/api/v2/disbursements/single",
        ),
    )

    with (
        patch.object(provider, "get_access_token", return_value="test-token"),
        patch(
            "app.providers.monnify.httpx.request",
            return_value=response,
        ) as mock_request,
    ):
        result = provider.initiate_transfer(
            amount_kobo=125000,
            reference="payout-ref-001",
            narration="Salary split payout",
            destination_account_number="0123456789",
            destination_account_name="John Doe",
            destination_bank_code="058",
        )

    assert result["status"] == "PENDING"
    assert mock_request.call_args.args == (
        "POST",
        f"{provider.base_url}/api/v2/disbursements/single",
    )

    payload = mock_request.call_args.kwargs["json"]
    assert payload["amount"] == 1250.0
    assert payload["reference"] == "payout-ref-001"
    assert payload["narration"] == "Salary split payout"
    assert payload["destinationAccountNumber"] == "0123456789"
    assert payload["destinationAccountName"] == "John Doe"
    assert payload["destinationBankCode"] == "058"
    assert payload["currency"] == "NGN"
    assert payload["async"] is True
    assert "sourceAccountNumber" not in payload

    assert mock_request.call_args.kwargs["headers"] == {
        "Authorization": "Bearer test-token",
        "Accept": "application/json",
    }
    assert mock_request.call_args.kwargs["timeout"] == 15.0


def test_initiate_transfer_includes_source_account(provider):
    response = httpx.Response(
        200,
        json=disbursement_response(),
        request=httpx.Request(
            "POST",
            "https://sandbox.monnify.com/api/v2/disbursements/single",
        ),
    )

    with (
        patch.object(provider, "get_access_token", return_value="test-token"),
        patch(
            "app.providers.monnify.httpx.request",
            return_value=response,
        ) as mock_request,
    ):
        provider.initiate_transfer(
            amount_kobo=125000,
            reference="payout-ref-001",
            narration="Salary split payout",
            destination_account_number="0123456789",
            destination_account_name="John Doe",
            destination_bank_code="058",
            source_account_number="9876543210",
        )

    assert mock_request.call_args.kwargs["json"]["sourceAccountNumber"] == "9876543210"


@pytest.mark.parametrize(
    "amount",
    [0, -100, 1.5, True, "100"],
)
def test_initiate_transfer_rejects_invalid_amount(provider, amount):
    with pytest.raises(ValueError):
        provider.initiate_transfer(
            amount_kobo=amount,
            reference="payout-ref-001",
            narration="Salary split payout",
            destination_account_number="0123456789",
            destination_account_name="John Doe",
            destination_bank_code="058",
        )


@pytest.mark.parametrize(
    "account_number",
    ["", "123", "012345678A", " 123456789"],
)
def test_initiate_transfer_rejects_invalid_destination_account(
    provider,
    account_number,
):
    with pytest.raises(ValueError):
        provider.initiate_transfer(
            amount_kobo=125000,
            reference="payout-ref-001",
            narration="Salary split payout",
            destination_account_number=account_number,
            destination_account_name="John Doe",
            destination_bank_code="058",
        )


@pytest.mark.parametrize(
    "field,value",
    [
        ("reference", ""),
        ("narration", ""),
        ("destination_account_name", ""),
        ("destination_bank_code", ""),
    ],
)
def test_initiate_transfer_rejects_empty_details(provider, field, value):
    details = {
        "reference": "payout-ref-001",
        "narration": "Salary split payout",
        "destination_account_name": "John Doe",
        "destination_bank_code": "058",
    }
    details[field] = value

    with pytest.raises(ValueError):
        provider.initiate_transfer(
            amount_kobo=125000,
            destination_account_number="0123456789",
            **details,
        )


def test_get_transfer_status_succeeds(provider):
    response = httpx.Response(
        200,
        json=disbursement_response(status="SUCCESS"),
        request=httpx.Request(
            "GET",
            "https://sandbox.monnify.com/api/v2/disbursements/single/summary",
        ),
    )

    with (
        patch.object(provider, "get_access_token", return_value="test-token"),
        patch(
            "app.providers.monnify.httpx.request",
            return_value=response,
        ) as mock_request,
    ):
        result = provider.get_transfer_status("payout-ref-001")

    assert result["status"] == "SUCCESS"
    assert mock_request.call_args.args[0] == "GET"
    assert mock_request.call_args.kwargs["params"] == {
        "reference": "payout-ref-001",
    }


def test_get_transfer_status_rejects_empty_reference(provider):
    with pytest.raises(ValueError):
        provider.get_transfer_status(" ")


def test_authorize_transfer_succeeds(provider):
    response = httpx.Response(
        200,
        json=disbursement_response(status="IN_PROGRESS"),
        request=httpx.Request(
            "POST",
            "https://sandbox.monnify.com/api/v2/disbursements/single/validate-otp",
        ),
    )

    with (
        patch.object(provider, "get_access_token", return_value="test-token"),
        patch(
            "app.providers.monnify.httpx.request",
            return_value=response,
        ) as mock_request,
    ):
        result = provider.authorize_transfer(
            "payout-ref-001",
            "123456",
        )

    assert result["status"] == "IN_PROGRESS"
    assert mock_request.call_args.args[0] == "POST"
    assert mock_request.call_args.kwargs["json"] == {
        "reference": "payout-ref-001",
        "authorizationCode": "123456",
    }


@pytest.mark.parametrize(
    "reference,authorization_code",
    [
        ("", "123456"),
        ("payout-ref-001", ""),
        ("payout-ref-001", " "),
    ],
)
def test_authorize_transfer_rejects_invalid_details(
    provider,
    reference,
    authorization_code,
):
    with pytest.raises(ValueError):
        provider.authorize_transfer(reference, authorization_code)


@pytest.mark.parametrize(
    "exception,error",
    [
        (httpx.TimeoutException("timeout"), MonnifyTimeoutError),
        (httpx.ConnectError("connection failed"), MonnifyUnavailableError),
    ],
)
def test_disbursement_request_handles_connection_errors(
    provider,
    exception,
    error,
):
    with (
        patch.object(provider, "get_access_token", return_value="test-token"),
        patch(
            "app.providers.monnify.httpx.request",
            side_effect=exception,
        ),
        pytest.raises(error),
    ):
        provider.get_transfer_status("payout-ref-001")


def test_disbursement_request_handles_http_error(provider):
    response = httpx.Response(
        400,
        request=httpx.Request(
            "GET",
            "https://sandbox.monnify.com/api/v2/disbursements/single/summary",
        ),
    )

    with (
        patch.object(provider, "get_access_token", return_value="test-token"),
        patch(
            "app.providers.monnify.httpx.request",
            return_value=response,
        ),
        pytest.raises(MonnifyAPIError),
    ):
        provider.get_transfer_status("payout-ref-001")


def test_disbursement_request_handles_invalid_json(provider):
    response = httpx.Response(
        200,
        content=b"not valid json",
        request=httpx.Request(
            "GET",
            "https://sandbox.monnify.com/api/v2/disbursements/single/summary",
        ),
    )

    with (
        patch.object(provider, "get_access_token", return_value="test-token"),
        patch(
            "app.providers.monnify.httpx.request",
            return_value=response,
        ),
        pytest.raises(MonnifyAPIError),
    ):
        provider.get_transfer_status("payout-ref-001")


@pytest.mark.parametrize(
    "response_data",
    [
        {},
        {"requestSuccessful": False},
        {"requestSuccessful": True},
        {"requestSuccessful": True, "responseBody": []},
        {"requestSuccessful": True, "responseBody": {}},
        {
            "requestSuccessful": True,
            "responseBody": {
                "reference": "different-reference",
                "status": "SUCCESS",
            },
        },
        {
            "requestSuccessful": True,
            "responseBody": {
                "reference": "payout-ref-001",
                "status": "",
            },
        },
    ],
)
def test_disbursement_request_rejects_malformed_response(
    provider,
    response_data,
):
    response = httpx.Response(
        200,
        json=response_data,
        request=httpx.Request(
            "GET",
            "https://sandbox.monnify.com/api/v2/disbursements/single/summary",
        ),
    )

    with (
        patch.object(provider, "get_access_token", return_value="test-token"),
        patch(
            "app.providers.monnify.httpx.request",
            return_value=response,
        ),
        pytest.raises(MonnifyAPIError),
    ):
        provider.get_transfer_status("payout-ref-001")
