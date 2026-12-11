from collections.abc import Generator
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models.beneficiary import Beneficiary
from app.models.split_rule import SplitRule
from app.models.user import User
from app.services.split_rule import (
    create_split_rule,
    delete_split_rule,
    get_user_split_rules,
    update_split_rule,
)


@pytest.fixture
def db() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    Base.metadata.create_all(engine)

    with Session(engine) as session:
        yield session

    Base.metadata.drop_all(engine)
    engine.dispose()


def create_test_user(db: Session) -> User:
    user = User(
        id=uuid4(),
        email=f"{uuid4()}@example.com",
        full_name="Test User",
        phone_number=f"+234{uuid4().int % 10**10:010d}",
        is_active=True,
    )
    db.add(user)
    db.commit()
    return user


def create_test_beneficiary(db: Session, user_id) -> Beneficiary:
    beneficiary = Beneficiary(
        user_id=user_id,
        account_number="0123456789",
        account_name="Test Beneficiary",
        bank_code="058",
        bank_name="GTBank",
        status="ACTIVE",
    )
    db.add(beneficiary)
    db.commit()
    return beneficiary


def test_create_fixed_split_rule(db: Session):
    user = create_test_user(db)
    beneficiary = create_test_beneficiary(db, user.id)

    rule = create_split_rule(
        user_id=user.id,
        beneficiary_id=beneficiary.id,
        method="fixed",
        value=500_000,
        priority=1,
        db=db,
    )

    saved = db.scalar(select(SplitRule).where(SplitRule.id == rule.id))

    assert saved is not None
    assert saved.user_id == user.id
    assert saved.beneficiary_id == beneficiary.id
    assert saved.method == "fixed"
    assert saved.value == 500_000
    assert saved.priority == 1
    assert saved.is_active is True


def test_create_percentage_split_rule(db: Session):
    user = create_test_user(db)
    beneficiary = create_test_beneficiary(db, user.id)

    rule = create_split_rule(
        user.id,
        beneficiary.id,
        "percentage",
        2_500,
        0,
        db,
    )

    assert rule.method == "percentage"
    assert rule.value == 2_500


def test_create_rule_rejects_another_users_beneficiary(db: Session):
    user = create_test_user(db)
    another_user = create_test_user(db)
    beneficiary = create_test_beneficiary(db, another_user.id)

    with pytest.raises(ValueError, match="Active beneficiary not found"):
        create_split_rule(
            user.id,
            beneficiary.id,
            "fixed",
            500_000,
            0,
            db,
        )


def test_create_rule_rejects_disabled_beneficiary(db: Session):
    user = create_test_user(db)
    beneficiary = create_test_beneficiary(db, user.id)
    beneficiary.status = "DISABLED"
    db.commit()

    with pytest.raises(ValueError, match="Active beneficiary not found"):
        create_split_rule(
            user.id,
            beneficiary.id,
            "fixed",
            500_000,
            0,
            db,
        )


@pytest.mark.parametrize(
    ("method", "value"),
    [
        ("fixed", 0),
        ("fixed", -100),
        ("percentage", 0),
        ("percentage", 10_001),
        ("unknown", 100),
        ("fixed", True),
    ],
)
def test_create_rule_rejects_invalid_values(db: Session, method, value):
    user = create_test_user(db)
    beneficiary = create_test_beneficiary(db, user.id)

    with pytest.raises(ValueError):
        create_split_rule(
            user.id,
            beneficiary.id,
            method,
            value,
            0,
            db,
        )


def test_list_rules_returns_only_users_rules(db: Session):
    user = create_test_user(db)
    another_user = create_test_user(db)

    beneficiary = create_test_beneficiary(db, user.id)
    another_beneficiary = create_test_beneficiary(db, another_user.id)

    own_rule = create_split_rule(
        user.id,
        beneficiary.id,
        "fixed",
        500_000,
        2,
        db,
    )
    create_split_rule(
        another_user.id,
        another_beneficiary.id,
        "fixed",
        300_000,
        1,
        db,
    )

    rules = get_user_split_rules(user.id, db)

    assert len(rules) == 1
    assert rules[0].id == own_rule.id


def test_list_rules_orders_by_priority(db: Session):
    user = create_test_user(db)
    first_beneficiary = create_test_beneficiary(db, user.id)

    second_beneficiary = Beneficiary(
        user_id=user.id,
        account_number="1234567890",
        account_name="Second Beneficiary",
        bank_code="011",
        bank_name="First Bank",
        status="ACTIVE",
    )
    db.add(second_beneficiary)
    db.commit()

    create_split_rule(
        user.id,
        first_beneficiary.id,
        "fixed",
        500_000,
        2,
        db,
    )
    create_split_rule(
        user.id,
        second_beneficiary.id,
        "fixed",
        300_000,
        1,
        db,
    )

    rules = get_user_split_rules(user.id, db)

    assert [rule.priority for rule in rules] == [1, 2]


def test_update_split_rule(db: Session):
    user = create_test_user(db)
    beneficiary = create_test_beneficiary(db, user.id)

    rule = create_split_rule(
        user.id,
        beneficiary.id,
        "fixed",
        500_000,
        1,
        db,
    )

    updated = update_split_rule(
        user.id,
        rule.id,
        {"method": "percentage", "value": 2_500, "priority": 3},
        db,
    )

    assert updated.method == "percentage"
    assert updated.value == 2_500
    assert updated.priority == 3


def test_update_rejects_invalid_percentage(db: Session):
    user = create_test_user(db)
    beneficiary = create_test_beneficiary(db, user.id)

    rule = create_split_rule(
        user.id,
        beneficiary.id,
        "fixed",
        500_000,
        1,
        db,
    )

    with pytest.raises(ValueError, match="cannot exceed"):
        update_split_rule(
            user.id,
            rule.id,
            {"method": "percentage", "value": 10_001},
            db,
        )


def test_update_rejects_another_users_rule(db: Session):
    user = create_test_user(db)
    another_user = create_test_user(db)
    beneficiary = create_test_beneficiary(db, another_user.id)

    rule = create_split_rule(
        another_user.id,
        beneficiary.id,
        "fixed",
        500_000,
        1,
        db,
    )

    with pytest.raises(ValueError, match="Split rule not found"):
        update_split_rule(
            user.id,
            rule.id,
            {"value": 600_000},
            db,
        )


def test_update_rejects_another_users_beneficiary(db: Session):
    user = create_test_user(db)
    another_user = create_test_user(db)

    beneficiary = create_test_beneficiary(db, user.id)
    another_beneficiary = create_test_beneficiary(db, another_user.id)

    rule = create_split_rule(
        user.id,
        beneficiary.id,
        "fixed",
        500_000,
        1,
        db,
    )

    with pytest.raises(ValueError, match="Active beneficiary not found"):
        update_split_rule(
            user.id,
            rule.id,
            {"beneficiary_id": another_beneficiary.id},
            db,
        )


def test_delete_split_rule(db: Session):
    user = create_test_user(db)
    beneficiary = create_test_beneficiary(db, user.id)

    rule = create_split_rule(
        user.id,
        beneficiary.id,
        "fixed",
        500_000,
        1,
        db,
    )

    delete_split_rule(user.id, rule.id, db)

    assert db.scalar(select(SplitRule).where(SplitRule.id == rule.id)) is None


def test_delete_rejects_another_users_rule(db: Session):
    user = create_test_user(db)
    another_user = create_test_user(db)
    beneficiary = create_test_beneficiary(db, another_user.id)

    rule = create_split_rule(
        another_user.id,
        beneficiary.id,
        "fixed",
        500_000,
        1,
        db,
    )

    with pytest.raises(ValueError, match="Split rule not found"):
        delete_split_rule(user.id, rule.id, db)
