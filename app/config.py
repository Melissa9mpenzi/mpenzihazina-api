from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    jwt_secret: str
    code_pepper: str
    resend_api_key: str = ""
    email_from: str = "mpenziHazina <login@example.com>"
    public_base_url: str = "http://localhost:8000"
    support_email: str = "support@example.com"
    free_year_days: int = 365
    cors_origins: str = ""


settings = Settings()
