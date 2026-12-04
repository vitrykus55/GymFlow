from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings, read from environment variables / .env file."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    project_name: str = "GymFlow API"
    version: str = "0.1.0"
    environment: str = "development"
    api_v1_prefix: str = "/api/v1"

    database_url: str = "postgresql+psycopg://gymflow:gymflow@localhost:5432/gymflow"
    jwt_secret_key: str = "local-development-only-change-this-secret"

    # Comma-separated list, e.g. "http://localhost:3000,https://gymflow.app"
    backend_cors_origins: str = "http://localhost:3000"

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.backend_cors_origins.split(",") if o.strip()]

    @model_validator(mode="after")
    def require_production_secret(self) -> "Settings":
        if self.environment == "production" and (
            len(self.jwt_secret_key) < 32 or "replace-with" in self.jwt_secret_key.lower()
        ):
            raise ValueError("Set JWT_SECRET_KEY to a random value of at least 32 characters")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
