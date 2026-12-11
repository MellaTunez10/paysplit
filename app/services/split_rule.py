from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.beneficiary import Beneficiary
from app.models.split_rule import SplitRule


def create_split_rule(
    user_id: UUID,
    beneficiary_id: UUID,
    method: str,
    value: int,
    priority: int,
    db: Session,
) -> SplitRule:
    beneficiary = db.scalar(
        select(Beneficiary).where(
            Beneficiary.id == beneficiary_id,
            Beneficiary.user_id == user_id,
            Beneficiary.status == "ACTIVE",
        )
    )

    if beneficiary is None:
        raise ValueError("Active beneficiary not found")

    if method not in {"fixed", "percentage"}:
        raise ValueError("Invalid split rule method")

    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError("Split rule value must be a positive integer")

    if method == "percentage" and value > 10_000:
        raise ValueError("Percentage value cannot exceed 10000 basis points")

    if isinstance(priority, bool) or not isinstance(priority, int) or priority < 0:
        raise ValueError("Priority must be a non-negative integer")

    rule = SplitRule(
        user_id=user_id,
        beneficiary_id=beneficiary_id,
        method=method,
        value=value,
        priority=priority,
        is_active=True,
    )

    try:
        db.add(rule)
        db.commit()
        db.refresh(rule)
        return rule
    except Exception:
        db.rollback()
        raise


def get_user_split_rules(
    user_id: UUID,
    db: Session,
) -> list[SplitRule]:
    return list(
        db.scalars(
            select(SplitRule)
            .where(SplitRule.user_id == user_id)
            .order_by(SplitRule.priority, SplitRule.created_at, SplitRule.id)
        ).all()
    )


def update_split_rule(
    user_id: UUID,
    rule_id: UUID,
    updates: dict,
    db: Session,
) -> SplitRule:
    rule = db.scalar(
        select(SplitRule).where(
            SplitRule.id == rule_id,
            SplitRule.user_id == user_id,
        )
    )

    if rule is None:
        raise ValueError("Split rule not found")

    if "beneficiary_id" in updates and updates["beneficiary_id"] is not None:
        beneficiary = db.scalar(
            select(Beneficiary).where(
                Beneficiary.id == updates["beneficiary_id"],
                Beneficiary.user_id == user_id,
                Beneficiary.status == "ACTIVE",
            )
        )

        if beneficiary is None:
            raise ValueError("Active beneficiary not found")

    new_method = updates.get("method", rule.method)
    new_value = updates.get("value", rule.value)

    if new_method not in {"fixed", "percentage"}:
        raise ValueError("Invalid split rule method")

    if isinstance(new_value, bool) or not isinstance(new_value, int) or new_value <= 0:
        raise ValueError("Split rule value must be a positive integer")

    if new_method == "percentage" and new_value > 10_000:
        raise ValueError("Percentage value cannot exceed 10000 basis points")

    try:
        for field, value in updates.items():
            if value is not None:
                setattr(rule, field, value)

        db.commit()
        db.refresh(rule)
        return rule
    except Exception:
        db.rollback()
        raise


def delete_split_rule(
    user_id: UUID,
    rule_id: UUID,
    db: Session,
) -> None:
    rule = db.scalar(
        select(SplitRule).where(
            SplitRule.id == rule_id,
            SplitRule.user_id == user_id,
        )
    )

    if rule is None:
        raise ValueError("Split rule not found")

    try:
        db.delete(rule)
        db.commit()
    except Exception:
        db.rollback()
        raise
