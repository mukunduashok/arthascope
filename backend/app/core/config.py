from functools import lru_cache
from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

from app.core.crypto import Cipher


class Settings(BaseSettings):
    """App settings, read from environment variables (or a local .env file); empty values count as unset."""

    model_config = SettingsConfigDict(
        env_file=".env", env_prefix="ARTHASCOPE_", extra="ignore", env_ignore_empty=True
    )

    # A full URL (development, tests) or the db_* parts below; one is required, with no default, so a
    # missing setting fails loudly rather than falling back to a known password.
    database_url: str = ""
    db_host: str = ""
    db_port: int = 5432
    db_name: str = "arthascope"
    db_user: str = "arthascope"
    db_password: SecretStr = SecretStr("")
    # Password of the restricted role the API and worker connect as; only `python -m app.db.roles` reads it.
    app_db_password: SecretStr = SecretStr("")
    # Fernet key used to encrypt secrets (Gmail token, PDF passwords) before they reach the DB.
    encryption_key: SecretStr

    google_client_id: str = ""
    google_client_secret: SecretStr = SecretStr("")
    google_redirect_uri: str = "http://localhost:8000/api/gmail/callback"

    # Extra host names the API answers to (comma-separated), besides localhost and the host of
    # google_redirect_uri. Requests with any other Host header are refused (DNS rebinding).
    allowed_hosts: str = ""

    # How far back a newly connected account's first sync reads; use "Backfill" for older mail.
    initial_lookback_days: int = Field(default=7, ge=1, le=3650)
    sync_interval_minutes: int = Field(default=30, ge=5)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    # Shared with the `backup` sidecar and `restore` service (docker-compose.yml): requests and dump files.
    backup_dir: Path = Path("/backups")
    # /docs, /redoc and /openapi.json describe every endpoint; off unless you are developing.
    enable_docs: bool = False
    # Built dashboard (frontend/dist); not served when missing.
    web_dir: Path = Path("web")

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_log_level(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _build_database_url(self) -> Self:
        if not self.database_url:
            if not self.db_host:
                raise ValueError(
                    "set ARTHASCOPE_DATABASE_URL, or ARTHASCOPE_DB_HOST with the other ARTHASCOPE_DB_* values"
                )
            # URL.create escapes the password, so any characters are safe in it.
            self.database_url = URL.create(
                "postgresql+psycopg",
                username=self.db_user,
                password=self.db_password.get_secret_value(),
                host=self.db_host,
                port=self.db_port,
                database=self.db_name,
            ).render_as_string(hide_password=False)
        return self

    @property
    def drive_redirect_uri(self) -> str:
        """Where Google returns after the Drive sign-in: the same host as the Gmail redirect, another path."""
        parts = urlsplit(self.google_redirect_uri)
        return f"{parts.scheme}://{parts.netloc}/api/backup/callback"

    @property
    def cipher(self) -> Cipher:
        return Cipher(self.encryption_key.get_secret_value())

    @property
    def trusted_hosts(self) -> frozenset[str]:
        hosts = {"localhost", "127.0.0.1", "::1", *(h.strip().lower() for h in self.allowed_hosts.split(","))}
        if redirect_host := urlsplit(self.google_redirect_uri).hostname:
            hosts.add(redirect_host)
        return frozenset(hosts - {""})


@lru_cache
def get_settings() -> Settings:
    return Settings()  # required fields come from the environment
