from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "PaySplit"
    APP_ENV: str = "development"
    SCHEDULER_SECRET: str = ""
    DEBUG: bool = False
    FRONTEND_URL: str = ""

    DATABASE_URL: str

    SUPABASE_URL: str
    SUPABASE_PUBLISHABLE_KEY: str
    SUPABASE_SECRET_KEY: str

    MONNIFY_BASE_URL: str
    MONNIFY_API_KEY: str
    MONNIFY_SECRET_KEY: str
    MONNIFY_CONTRACT_CODE: str

    DOJAH_BASE_URL: str
    DOJAH_APP_ID: str
    DOJAH_PUBLIC_KEY: str
    DOJAH_PRIVATE_KEY: str
    DOJAH_REQUIRE_NAME_MATCH: bool = True
    DOJAH_SELFIE_MATCH_THRESHOLD: int = 90
    DOJAH_WEBHOOK_SECRET: str = ""
    DOJAH_WIDGET_ID: str = ""

    BREVO_API_KEY: str
    BREVO_SMTP_HOST: str
    BREVO_SMTP_PORT: int
    BREVO_SMTP_LOGIN: str
    BREVO_SMTP_KEY: str
    EMAIL_FROM: str

    @model_validator(mode="after")
    def validate_production_settings(self):
        if self.APP_ENV.lower() == "production":
            if self.DEBUG:
                raise ValueError("DEBUG must be False in production.")
            if not self.SCHEDULER_SECRET.strip():
                raise ValueError("SCHEDULER_SECRET is required in production.")
        return self

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


settings = Settings()
