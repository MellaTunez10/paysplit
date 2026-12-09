from decimal import Decimal
from typing import Any, cast

import pytest

from app.services.split_engine import calculate_split


def test_calculate_split():
    result = calculate_split(
        amount_kobo=1_000_000,
        allocations={
            "savings": Decimal("20"),
            "bills": Decimal("30"),
            "spending": Decimal("50"),
        },
    )

    assert result == {
        "savings": 200_000,
        "bills": 300_000,
        "spending": 500_000,
    }

    assert sum(result.values()) == 1_000_000


def test_calculate_split_handles_remainder():
    result = calculate_split(
        amount_kobo=100,
        allocations={
            "savings": Decimal("33.33"),
            "bills": Decimal("33.33"),
            "spending": Decimal("33.34"),
        },
    )

    assert result == {
        "savings": 33,
        "bills": 33,
        "spending": 34,
    }

    assert sum(result.values()) == 100


def test_rejects_zero_amount():
    with pytest.raises(ValueError, match="Amount must be greater than zero"):
        calculate_split(
            amount_kobo=0,
            allocations={"savings": Decimal("100")},
        )


def test_rejects_empty_allocations():
    with pytest.raises(ValueError, match="At least one allocation is required"):
        calculate_split(
            amount_kobo=100_000,
            allocations={},
        )


def test_rejects_percentages_not_equal_to_100():
    with pytest.raises(ValueError, match="Allocation percentages must total 100%"):
        calculate_split(
            amount_kobo=100_000,
            allocations={
                "savings": Decimal("20"),
                "bills": Decimal("30"),
            },
        )


def test_rejects_negative_percentages():
    with pytest.raises(ValueError, match="Allocation percentages must be positive"):
        calculate_split(
            amount_kobo=100_000,
            allocations={
                "savings": Decimal("-20"),
                "bills": Decimal("120"),
            },
        )


def test_rejects_float_amount():
    with pytest.raises(ValueError, match="Amount must be an integer number of kobo"):
        calculate_split(
            amount_kobo=cast(Any, 100.5),
            allocations={"savings": Decimal("100")},
        )


def test_rejects_boolean_amount():
    with pytest.raises(ValueError, match="Amount must be an integer number of kobo"):
        calculate_split(
            amount_kobo=cast(Any, True),
            allocations={"savings": Decimal("100")},
        )


def test_rejects_non_dictionary_allocations():
    with pytest.raises(ValueError, match="Allocations must be a dictionary"):
        calculate_split(
            amount_kobo=100_000,
            allocations=cast(Any, [("savings", Decimal("100"))]),
        )


def test_rejects_float_percentages():
    with pytest.raises(
        ValueError, match="Allocation percentages must be Decimal values"
    ):
        calculate_split(
            amount_kobo=100_000,
            allocations={"savings": cast(Any, 100.0)},
        )


def test_rejects_empty_allocation_name():
    with pytest.raises(ValueError, match="Allocation names cannot be empty"):
        calculate_split(
            amount_kobo=100_000,
            allocations={"": Decimal("100")},
        )


def test_rejects_whitespace_allocation_name():
    with pytest.raises(ValueError, match="Allocation names cannot be empty"):
        calculate_split(
            amount_kobo=100_000,
            allocations={"   ": Decimal("100")},
        )
