import hashlib
import hmac
from unittest.mock import patch

import httpx
import pytest

from app.providers.dojah import (
    DojahAPIError,
    DojahProvider,
    DojahTimeoutError,
    DojahUnavailableError,
)


@pytest.fixture
def provider():
    return DojahProvider()


@patch("app.providers.dojah.httpx.get")
def test_bvn_request_succeeds(mock_get, provider):
    expected = {"entity": {"first_name": {"status": True}}}
    mock_get.return_value = httpx.Response(
        200,
        json=expected,
        request=httpx.Request("GET", "https://sandbox.dojah.io"),
    )

    result = provider.verify_identity("bvn", "22222222222")

    assert result == expected
    assert mock_get.call_args.kwargs["params"] == {"bvn": "22222222222"}


@patch("app.providers.dojah.httpx.get")
def test_nin_request_succeeds(mock_get, provider):
    expected = {"entity": {"first_name": "Test"}}
    mock_get.return_value = httpx.Response(
        200,
        json=expected,
        request=httpx.Request("GET", "https://sandbox.dojah.io"),
    )

    result = provider.verify_identity("nin", "70123456789")

    assert result == expected
    assert mock_get.call_args.kwargs["params"] == {"nin": "70123456789"}


@patch("app.providers.dojah.httpx.get")
def test_request_timeout(mock_get, provider):
    mock_get.side_effect = httpx.TimeoutException("Request timed out")

    with pytest.raises(DojahTimeoutError):
        provider.verify_identity("bvn", "22222222222")


@patch("app.providers.dojah.httpx.get")
def test_connection_failure(mock_get, provider):
    request = httpx.Request("GET", "https://sandbox.dojah.io")
    mock_get.side_effect = httpx.RequestError(
        "Connection failed",
        request=request,
    )

    with pytest.raises(DojahUnavailableError):
        provider.verify_identity("bvn", "22222222222")


@patch("app.providers.dojah.httpx.get")
def test_unsuccessful_http_response(mock_get, provider):
    mock_get.return_value = httpx.Response(
        500,
        request=httpx.Request("GET", "https://sandbox.dojah.io"),
    )

    with pytest.raises(DojahAPIError):
        provider.verify_identity("bvn", "22222222222")


@patch("app.providers.dojah.httpx.get")
def test_invalid_json_response(mock_get, provider):
    mock_get.return_value = httpx.Response(
        200,
        content=b"not valid json",
        request=httpx.Request("GET", "https://sandbox.dojah.io"),
    )

    with pytest.raises(DojahAPIError):
        provider.verify_identity("bvn", "22222222222")


@pytest.mark.parametrize(
    "response_data",
    [
        {},
        {"entity": None},
        {"entity": "invalid"},
        {"entity": []},
    ],
)
@patch("app.providers.dojah.httpx.get")
def test_malformed_response_structure(
    mock_get,
    provider,
    response_data,
):
    mock_get.return_value = httpx.Response(
        200,
        json=response_data,
        request=httpx.Request("GET", "https://sandbox.dojah.io"),
    )

    with pytest.raises(DojahAPIError):
        provider.verify_identity("bvn", "22222222222")


def test_unsupported_verification_method(provider):
    with pytest.raises(ValueError):
        provider.verify_identity("passport", "12345678901")


@pytest.mark.parametrize(
    ("method", "number", "endpoint"),
    [
        ("bvn", "22222222222", "/v1/kyc/bvn/verify"),
        ("nin", "70123456789", "/api/v1/kyc/nin/verify"),
    ],
)
@patch("app.providers.dojah.httpx.post")
def test_selfie_verification_succeeds(
    mock_post,
    provider,
    method,
    number,
    endpoint,
):
    expected = {
        "entity": {
            "selfie_verification": {
                "match": True,
                "confidence_value": 95,
            }
        }
    }
    mock_post.return_value = httpx.Response(
        200,
        json=expected,
        request=httpx.Request("POST", f"https://sandbox.dojah.io{endpoint}"),
    )

    result = provider.verify_selfie(method, number, "base64-selfie-data")

    assert result == expected
    assert mock_post.call_args.args[0].endswith(endpoint)
    assert mock_post.call_args.kwargs["json"] == {
        method: number,
        "selfie_image": "base64-selfie-data",
    }


def test_selfie_verification_rejects_unsupported_method(provider):
    with pytest.raises(ValueError):
        provider.verify_selfie("passport", "12345678901", "selfie")


@pytest.mark.parametrize(
    ("number", "selfie"),
    [
        ("123", "selfie"),
        ("1234567890a", "selfie"),
        ("12345678901", ""),
    ],
)
def test_selfie_verification_rejects_invalid_input(
    provider,
    number,
    selfie,
):
    with pytest.raises(ValueError):
        provider.verify_selfie("bvn", number, selfie)


@patch("app.providers.dojah.httpx.post")
def test_selfie_verification_timeout(mock_post, provider):
    mock_post.side_effect = httpx.TimeoutException("Request timed out")

    with pytest.raises(DojahTimeoutError):
        provider.verify_selfie("bvn", "22222222222", "selfie")


@patch("app.providers.dojah.httpx.post")
def test_selfie_verification_connection_failure(mock_post, provider):
    request = httpx.Request("POST", "https://sandbox.dojah.io")
    mock_post.side_effect = httpx.RequestError(
        "Connection failed",
        request=request,
    )

    with pytest.raises(DojahUnavailableError):
        provider.verify_selfie("bvn", "22222222222", "selfie")


@patch("app.providers.dojah.httpx.post")
def test_selfie_verification_http_error(mock_post, provider):
    mock_post.return_value = httpx.Response(
        500,
        request=httpx.Request("POST", "https://sandbox.dojah.io"),
    )

    with pytest.raises(DojahAPIError):
        provider.verify_selfie("bvn", "22222222222", "selfie")


@patch("app.providers.dojah.httpx.post")
def test_selfie_verification_invalid_json(mock_post, provider):
    mock_post.return_value = httpx.Response(
        200,
        content=b"not valid json",
        request=httpx.Request("POST", "https://sandbox.dojah.io"),
    )

    with pytest.raises(DojahAPIError):
        provider.verify_selfie("bvn", "22222222222", "selfie")


@pytest.mark.parametrize(
    "response_data",
    [{}, {"entity": None}, {"entity": "invalid"}, {"entity": []}],
)
@patch("app.providers.dojah.httpx.post")
def test_selfie_verification_malformed_response(
    mock_post,
    provider,
    response_data,
):
    mock_post.return_value = httpx.Response(
        200,
        json=response_data,
        request=httpx.Request("POST", "https://sandbox.dojah.io"),
    )

    with pytest.raises(DojahAPIError):
        provider.verify_selfie("bvn", "22222222222", "selfie")


def test_valid_webhook_signature(provider):
    provider.webhook_secret = "test-webhook-secret"
    raw_body = b'{"verification_status":"Completed"}'

    signature = hmac.new(
        b"test-webhook-secret",
        raw_body,
        hashlib.sha256,
    ).hexdigest()

    assert provider.verify_webhook_signature(raw_body, signature) is True


def test_webhook_signature_rejected_when_secret_is_missing(provider):
    provider.webhook_secret = ""

    assert (
        provider.verify_webhook_signature(
            b'{"verification_status":"Completed"}',
            "a" * 64,
        )
        is False
    )


def test_invalid_webhook_signature(provider):
    provider.webhook_secret = "test-webhook-secret"

    assert (
        provider.verify_webhook_signature(
            b'{"verification_status":"Completed"}',
            "0" * 64,
        )
        is False
    )


@pytest.mark.parametrize(
    "signature",
    [None, "", "invalid", "a" * 63, "g" * 64],
)
def test_malformed_webhook_signature(provider, signature):
    provider.webhook_secret = "test-webhook-secret"

    assert provider.verify_webhook_signature(b"payload", signature) is False
