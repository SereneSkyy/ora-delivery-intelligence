"""Application settings.

All settings come from environment variables (or the .env file), never from code.
That keeps secrets out of Git and lets the same code run on any machine.
"""

from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Read ../.env (repository root) and .env (backend folder). Extra keys are ignored.
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Ora Delivery Intelligence"
    app_env: str = "development"  # development | test | production

    # Secrets. The defaults are for local development only.
    secret_key: str = "change-me-in-development"
    pseudonym_key: str = "change-me-too"

    database_url: str = "postgresql+psycopg://ora:ora_dev_password@localhost:5432/ora_di"

    # Comma-separated list of web addresses allowed to call the API from a browser.
    cors_origins: str = "http://localhost:5173"

    smtp_host: str = "localhost"
    smtp_port: int = 1025

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @model_validator(mode="after")
    def _refuse_default_secrets_in_production(self) -> "Settings":
        # Safety net: the app refuses to start in production with the sample secrets.
        if self.is_production and (
            "change-me" in self.secret_key or "change-me" in self.pseudonym_key
        ):
            raise ValueError("Set real SECRET_KEY and PSEUDONYM_KEY values for production.")
        return self


@lru_cache
def get_settings() -> Settings:
    """Create the settings once and reuse them."""
    return Settings()
