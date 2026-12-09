from decimal import Decimal
from typing import Any, cast

import pytest

from app.services.split_engine import Allocation, Rule, calculate_split, plan_split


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


def test_plan_split_with_fixed_and_percentage_rules():
    rules = [
        Rule("1", "fixed", 60_000, 1, 1),
        Rule("2", "percent", 1000, 2, 2),
    ]

    plan, remaining = plan_split(
        salary=600_000,
        available=600_000,
        rules=rules,
    )

    assert plan == [
        Allocation("1", 60_000, 60_000),
        Allocation("2", 60_000, 60_000),
    ]
    assert remaining == 480_000


def test_plan_split_skips_rules_with_insufficient_funds():
    rules = [
        Rule("1", "fixed", 100_000, 1, 1),
        Rule("2", "fixed", 150_000, 2, 2),
    ]

    plan, remaining = plan_split(
        salary=200_000,
        available=200_000,
        rules=rules,
    )

    assert plan[0].allocated == 100_000
    assert plan[1].allocated == 0
    assert plan[1].skip_reason == "insufficient_funds"
    assert remaining == 100_000


def test_plan_split_with_zero_rules():
    plan, remaining = plan_split(
        salary=200_000,
        available=200_000,
        rules=[],
    )

    assert plan == []
    assert remaining == 200_000


def test_plan_split_respects_priority():
    rules = [
        Rule("2", "fixed", 50_000, 2, 1),
        Rule("1", "fixed", 100_000, 1, 2),
    ]

    plan, remaining = plan_split(
        salary=200_000,
        available=200_000,
        rules=rules,
    )

    assert [allocation.rule_id for allocation in plan] == ["1", "2"]
    assert remaining == 50_000


def test_plan_split_uses_available_funds():
    rules = [
        Rule("1", "fixed", 100_000, 1, 1),
        Rule("2", "fixed", 100_000, 2, 2),
    ]

    plan, remaining = plan_split(
        salary=200_000,
        available=150_000,
        rules=rules,
    )

    assert plan[0].allocated == 100_000
    assert plan[1].allocated == 0
    assert plan[1].skip_reason == "insufficient_funds"
    assert remaining == 50_000
