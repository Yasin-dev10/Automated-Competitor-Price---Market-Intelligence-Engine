from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = Field(
        default="postgresql://pricing:pricing@localhost:5432/pricing_intelligence"
    )
    scrape_min_delay_seconds: float = 1.5
    scrape_max_delay_seconds: float = 4.0
    scrape_max_retries: int = 3
    request_timeout_ms: int = 30_000
    headless: bool = True
    jwt_secret: str | None = None
    jwt_algorithm: str = "HS256"
    tenant_auth_mode: str = "dev"
    frontend_origin: str = "http://localhost:3000"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")


@lru_cache
def get_settings() -> Settings:
    return Settings()
