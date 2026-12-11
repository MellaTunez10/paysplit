import json
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.providers.dojah import dojah
from app.providers.monnify import (
    MonnifyAPIError,
    MonnifyTimeoutError,
    MonnifyUnavailableError,
    monnify,
)
from app.services.funding import process_funding_webhook
from app.services.kyc import process_kyc_webhook
from app.services.payout import process_payout_webhook

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["Webhooks"])


@router.post("/monnify", status_code=status.HTTP_200_OK)
async def monnify_webhook(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    raw_body = await request.body()
    signature = request.headers.get("monnify-signature")

    is_production = settings.APP_ENV.lower() == "production"

    if is_production and not signature:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing webhook signature.",
        )

    if signature and not monnify.verify_webhook_signature(
        raw_body,
        signature,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid webhook signature.",
        )

    try:
        payload: Any = json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid webhook payload.",
        ) from exc

    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid webhook payload.",
        )

    event_type = payload.get("eventType")

    payout_events = {
        "SUCCESSFUL_DISBURSEMENT": "SUCCESS",
        "FAILED_DISBURSEMENT": "FAILED",
        "REVERSED_DISBURSEMENT": "REVERSED",
    }

    if event_type in payout_events:
        event_data = payload.get("eventData")

        if not isinstance(event_data, dict):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid webhook event data.",
            )

        reference = event_data.get("reference")
        amount = event_data.get("amount")
        currency = event_data.get("currency")
        transaction_reference = event_data.get("transactionReference")

        if not isinstance(reference, str) or not reference.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Missing payout reference.",
            )

        if amount is None or currency is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Missing payout amount or currency.",
            )

        try:
            transfer = process_payout_webhook(
                provider_reference=reference,
                amount=amount,
                currency=currency,
                provider_status=payout_events[event_type],
                transaction_reference=transaction_reference,
                db=db,
            )

            return {
                "status": "processed",
                "provider_reference": transfer.provider_reference,
                "transfer_status": transfer.status,
            }

        except ValueError as exc:
            if str(exc) == "Payout transfer not found":
                logger.warning(
                    "Monnify webhook received for unknown payout reference: %s",
                    reference,
                )
                return {"status": "ignored"}

            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Payout verification failed.",
            ) from exc

    if event_type != "SUCCESSFUL_TRANSACTION":
        return {"status": "ignored"}

    event_data = payload.get("eventData")

    if not isinstance(event_data, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid webhook event data.",
        )

    payment_reference = event_data.get("paymentReference")

    if not isinstance(payment_reference, str) or not payment_reference.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing payment reference.",
        )

    try:
        funding = process_funding_webhook(
            payment_reference=payment_reference.strip(),
            db=db,
        )

        return {
            "status": "processed",
            "payment_reference": funding.payment_reference,
            "funding_status": funding.status,
        }

    except ValueError as exc:
        if str(exc) == "Funding record not found":
            logger.warning(
                "Monnify webhook received for unknown payment reference: %s",
                payment_reference,
            )
            return {"status": "ignored"}

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Funding verification failed.",
        ) from exc

    except MonnifyTimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Payment verification timed out. Please retry.",
        ) from exc

    except MonnifyUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Payment provider is temporarily unavailable.",
        ) from exc

    except MonnifyAPIError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Payment provider could not verify the transaction.",
        ) from exc


@router.post("/dojah", status_code=status.HTTP_200_OK)
async def dojah_webhook(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    raw_body = await request.body()
    signature = request.headers.get("x-dojah-signature")

    if not dojah.verify_webhook_signature(raw_body, signature):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid webhook signature.",
        )

    try:
        payload: Any = json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid webhook payload.",
        ) from exc

    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid webhook payload.",
        )

    try:
        return process_kyc_webhook(payload, db)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid KYC webhook payload.",
        ) from exc
