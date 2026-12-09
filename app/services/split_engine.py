from decimal import Decimal


def calculate_split(
    amount_kobo: int,
    allocations: dict[str, Decimal],
) -> dict[str, int]:

    if isinstance(amount_kobo, bool) or not isinstance(amount_kobo, int):
        raise ValueError("Amount must be an integer number of kobo")

    if not isinstance(allocations, dict):
        raise ValueError("Allocations must be a dictionary")

    if any(not isinstance(percentage, Decimal) for percentage in allocations.values()):
        raise ValueError("Allocation percentages must be Decimal values")

    if amount_kobo <= 0:
        raise ValueError("Amount must be greater than zero")

    if not allocations:
        raise ValueError("At least one allocation is required")

    if any(not name.strip() for name in allocations):
        raise ValueError("Allocation names cannot be empty")

    if any(
        not percentage.is_finite() or percentage <= 0
        for percentage in allocations.values()
    ):
        raise ValueError("Allocation percentages must be positive")

    if sum(allocations.values(), Decimal("0")) != Decimal("100"):
        raise ValueError("Allocation percentages must total 100%")

    results = {}
    remainders = {}

    for name, percentage in allocations.items():
        exact_amount = Decimal(amount_kobo) * percentage / Decimal("100")

        whole_amount = int(exact_amount)

        results[name] = whole_amount
        remainders[name] = exact_amount - whole_amount

    remaining_kobo = amount_kobo - sum(results.values())

    ranked_allocations = sorted(
        remainders,
        key=lambda name: remainders[name],
        reverse=True,
    )

    for name in ranked_allocations[:remaining_kobo]:
        results[name] += 1

    return results
