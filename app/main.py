from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.api.routes.auth import router as auth_router
from app.api.routes.beneficiaries import router as beneficiaries_router
from app.api.routes.dashboard import router as dashboard_router
from app.api.routes.kyc import router as kyc_router
from app.api.routes.notifications import router as notifications_router
from app.api.routes.payouts import router as payouts_router
from app.api.routes.receipts import router as receipts_router
from app.api.routes.reserved_accounts import router as reserved_accounts_router
from app.api.routes.scheduler import router as scheduler_router
from app.api.routes.split_rules import router as split_rules_router
from app.api.routes.transactions import router as transactions_router
from app.api.routes.wallet import router as wallet_router
from app.api.routes.webhooks import router as webhooks_router
from app.core.config import settings
from app.core.limiter import limiter

app = FastAPI(
    title=settings.APP_NAME,
    debug=settings.DEBUG,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=(
        [settings.FRONTEND_URL.rstrip("/")] if settings.FRONTEND_URL.strip() else []
    ),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Accept",
        "Authorization",
        "Content-Type",
        "Origin",
        "X-Requested-With",
    ],
)

app.state.limiter = limiter

app.add_exception_handler(
    RateLimitExceeded,
    _rate_limit_exceeded_handler,
)

app.include_router(auth_router)
app.include_router(dashboard_router)
app.include_router(kyc_router)
app.include_router(notifications_router)
app.include_router(wallet_router)
app.include_router(webhooks_router)
app.include_router(reserved_accounts_router)
app.include_router(beneficiaries_router)
app.include_router(split_rules_router)
app.include_router(payouts_router)
app.include_router(scheduler_router)
app.include_router(receipts_router)
app.include_router(transactions_router)


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "app": settings.APP_NAME,
        "environment": settings.APP_ENV,
    }
