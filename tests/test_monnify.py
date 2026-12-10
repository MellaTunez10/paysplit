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
