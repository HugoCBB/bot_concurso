from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

APP_DIR = Path(__file__).resolve().parent.parent.parent
ENV_FILE = APP_DIR / ".env"

load_dotenv(ENV_FILE)


class __Settings(BaseSettings):

    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/concursos"

    redis_url: str = "redis://localhost:6379/0"

    cors_url: str = "http://localhost:3000"

    admin_api_key: Optional[str] = None

    inlabs_email: Optional[str] = None
    inlabs_password: Optional[str] = None

    sentry_dsn: Optional[str] = None
    environment: str = "development"

    scrape_hora: int = 8
    scrape_lock_ttl: int = 60 * 35
    scrape_drop_threshold: float = 0.4

    s3_endpoint: Optional[str] = None
    s3_region: str = "us-west-1"
    s3_access_key: Optional[str] = None
    s3_secret_key: Optional[str] = None
    s3_bucket: str = "editais-bot-concurso"

    @field_validator(
        "database_url", "redis_url", "cors_url", "s3_region", "s3_bucket", "environment", mode="before"
    )
    @classmethod
    def _fallback_on_empty(cls, value, info):
        """Trata string vazia como ausente.

        Secret nao configurado no GitHub Actions chega como "", nao como None.
        """
        if value is None or (isinstance(value, str) and value.strip() == ""):
            return cls.model_fields[info.field_name].default
        return value


setting = __Settings()
