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
