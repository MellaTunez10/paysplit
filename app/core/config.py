from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "PaySplit"
    APP_ENV: str = "development"
    DEBUG: bool = False
    FRONTEND_URL: str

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

    BREVO_API_KEY: str
    BREVO_SMTP_HOST: str
    BREVO_SMTP_PORT: int
    BREVO_SMTP_LOGIN: str
    BREVO_SMTP_KEY: str
    EMAIL_FROM: str

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


settings = Settings()
