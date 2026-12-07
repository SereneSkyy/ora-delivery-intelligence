"""Application settings.

All settings come from environment variables (or the .env file), never from code.
That keeps secrets out of Git and lets the same code run on any machine.
"""

from functools import lru_cache
from pathlib import Path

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
    secret_key: str = "change-me-in-development-0123456789abcdef"  # noqa: S105
    pseudonym_key: str = "change-me-too-0123456789abcdef0123456789"  # noqa: S105

    database_url: str = "postgresql+psycopg://ora:ora_dev_password@localhost:5432/ora_di"

    # Comma-separated list of web addresses allowed to call the API from a browser.
    cors_origins: str = "http://localhost:5173"

    smtp_host: str = "localhost"
    smtp_port: int = 1025
    alert_sender: str = "ora-di@localhost"
    alert_recipient: str = "demo@example.com"
    alert_threshold: int = 60
    # Productive hours per person per working day, for "likely late" checks (admin-editable).
    capacity_hours_per_day: float = 6.0
    # Where people can read the alert e-mails (Mailpit in the demo). Shown on the admin page.
    mailbox_url: str = "http://localhost:8025"
    data_repos_dir: Path = Path(__file__).resolve().parents[3] / "data" / "repos"
    data_models_dir: Path = Path(__file__).resolve().parents[3] / "data" / "models"
    model_artifacts_to_keep: int = 3  # per project; older model files are deleted

    # Login security
    access_token_minutes: int = 15
    refresh_token_days: int = 7
    max_failed_logins: int = 5
    lockout_minutes: int = 15
    login_attempts_per_window: int = 10  # per client address
    login_window_seconds: int = 300

    # Data retention (used by `python -m app.cli purge-expired`)
    audit_retention_days: int = 365
    revoked_token_retention_days: int = 30

    # Least-privilege database account the API uses at run time (created by
    # `python -m app.cli provision-db-role`, which runs as the database owner).
    app_db_user: str = "ora_app"
    app_db_password: str = ""

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def repo_data_dir(self) -> Path:
        return self.data_repos_dir.expanduser().resolve()

    @property
    def models_dir(self) -> Path:
        return self.data_models_dir.expanduser().resolve()

    @model_validator(mode="after")
    def _refuse_default_secrets_in_production(self) -> "Settings":
        if len(self.secret_key.encode()) < 32 or len(self.pseudonym_key.encode()) < 32:
            raise ValueError("SECRET_KEY and PSEUDONYM_KEY must each contain at least 32 bytes.")
        # Safety net: the app refuses to start in production with the sample secrets.
        samples = ("change-me", "replace-with")
        if self.is_production and any(
            marker in value
            for marker in samples
            for value in (self.secret_key, self.pseudonym_key, self.app_db_password)
        ):
            raise ValueError(
                "Set real SECRET_KEY, PSEUDONYM_KEY and APP_DB_PASSWORD values for production."
            )
        return self


@lru_cache
def get_settings() -> Settings:
    """Create the settings once and reuse them."""
    return Settings()
