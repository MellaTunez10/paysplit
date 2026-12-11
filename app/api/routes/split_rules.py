from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.limiter import limiter
from app.db.session import get_db
from app.schemas.split_rule import (
    SplitRuleCreate,
    SplitRuleResponse,
    SplitRuleUpdate,
)
from app.services.split_rule import (
    create_split_rule,
    delete_split_rule,
    get_user_split_rules,
    update_split_rule,
)

router = APIRouter(prefix="/split-rules", tags=["Split Rules"])


@router.post(
    "",
    response_model=SplitRuleResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("10/hour")
def add_split_rule(
    request: Request,
    data: SplitRuleCreate,
    current_user: Annotated[Any, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    try:
        return create_split_rule(
            user_id=UUID(str(current_user.id)),
            beneficiary_id=data.beneficiary_id,
            method=data.method,
            value=data.value,
            priority=data.priority,
            db=db,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.get(
    "",
    response_model=list[SplitRuleResponse],
    status_code=status.HTTP_200_OK,
)
def list_split_rules(
    current_user: Annotated[Any, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    return get_user_split_rules(
        user_id=UUID(str(current_user.id)),
        db=db,
    )


@router.patch(
    "/{rule_id}",
    response_model=SplitRuleResponse,
    status_code=status.HTTP_200_OK,
)
def edit_split_rule(
    rule_id: UUID,
    data: SplitRuleUpdate,
    current_user: Annotated[Any, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    try:
        return update_split_rule(
            user_id=UUID(str(current_user.id)),
            rule_id=rule_id,
            updates=data.model_dump(exclude_unset=True),
            db=db,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.delete(
    "/{rule_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_split_rule(
    rule_id: UUID,
    current_user: Annotated[Any, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    try:
        delete_split_rule(
            user_id=UUID(str(current_user.id)),
            rule_id=rule_id,
            db=db,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
