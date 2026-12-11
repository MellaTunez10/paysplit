from typing import Annotated, Any
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Response,
    status,
)
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.schemas.transaction import TransactionHistoryResponse
from app.services.statements import (
    generate_csv_statement,
    generate_pdf_statement,
)
from app.services.transactions import get_transaction_history

router = APIRouter(prefix="/transactions", tags=["Transactions"])


@router.get(
    "",
    response_model=TransactionHistoryResponse,
    status_code=status.HTTP_200_OK,
)
def read_transaction_history(
    current_user: Annotated[Any, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    try:
        return get_transaction_history(
            db=db,
            user_id=UUID(str(current_user.id)),
            limit=limit,
            offset=offset,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.get("/statement.csv", response_class=Response)
def download_csv_statement(
    current_user: Annotated[Any, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    try:
        content = generate_csv_statement(
            db=db,
            user_id=UUID(str(current_user.id)),
        )
        return Response(
            content=content,
            media_type="text/csv",
            headers={
                "Content-Disposition": 'attachment; filename="paysplit-statement.csv"'
            },
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.get("/statement.pdf", response_class=Response)
def download_pdf_statement(
    current_user: Annotated[Any, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    try:
        content = generate_pdf_statement(
            db=db,
            user_id=UUID(str(current_user.id)),
        )
        return Response(
            content=content,
            media_type="application/pdf",
            headers={
                "Content-Disposition": 'attachment; filename="paysplit-statement.pdf"'
            },
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
