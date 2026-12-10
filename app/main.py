from fastapi import FastAPI
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.api.routes.auth import router as auth_router
from app.api.routes.kyc import router as kyc_router
from app.api.routes.wallet import router as wallet_router
from app.api.routes.webhooks import router as webhooks_router
from app.core.config import settings
from app.core.limiter import limiter

app = FastAPI(
    title=settings.APP_NAME,
    debug=settings.DEBUG,
)

app.state.limiter = limiter

app.add_exception_handler(
    RateLimitExceeded,
    _rate_limit_exceeded_handler,
)

app.include_router(auth_router)
app.include_router(kyc_router)
app.include_router(wallet_router)
app.include_router(webhooks_router)


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "app": settings.APP_NAME,
        "environment": settings.APP_ENV,
    }
