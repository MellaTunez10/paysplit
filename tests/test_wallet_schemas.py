import pytest
from pydantic import ValidationError

from app.schemas.wallet import (
    WalletFundingRequest,
    WalletFundingResponse,
)


def test_valid_wallet_funding_request():
    request = WalletFundingRequest(amount_kobo=500_000)

    assert request.amount_kobo == 500_000


@pytest.mark.parametrize(
    "amount",
    [0, -100, True, 500.5, "500000"],
)
def test_reject_invalid_funding_amounts(amount):
    with pytest.raises(ValidationError):
        WalletFundingRequest(amount_kobo=amount)


def test_valid_wallet_funding_response():
    response = WalletFundingResponse(
        payment_reference="PAY-123456",
        checkout_url="https://checkout.example.com",
        amount_kobo=500_000,
        currency="NGN",
        status="PENDING",
    )

    assert response.amount_kobo == 500_000
    assert response.currency == "NGN"
    assert response.status == "PENDING"
