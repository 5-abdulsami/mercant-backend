"""Application configuration.

All configuration comes from environment variables prefixed with ``MERCANT_`` (or a local
``.env`` file). In AWS, ECS task definitions inject non-secret configuration from SSM Parameter
Store (``/mercant/{env}/...``) and secrets (DB password) from Secrets Manager. Nothing here may
hold a real secret as a default.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal
from urllib.parse import quote_plus

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["local", "test", "dev", "prod"]

_LOCAL_ONLY_MOCK_SECRET = "local-dev-only-mock-secret-not-for-aws"  # noqa: S105 - mock IdP only


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="MERCANT_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: Environment = "local"
    service_name: str = "mercant-api"
    version: str = "0.1.0"
    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "json"
    enable_api_docs: bool = True

    # --- Database -------------------------------------------------------------------------
    # Either a full URL, or components (ECS injects DB_PASSWORD from Secrets Manager).
    database_url: str | None = None
    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "mercant"
    db_user: str = "mercant_app"
    db_password: SecretStr = SecretStr("mercant_app")
    # Owner role used only by Alembic (DDL). The API runs as the non-owner app role so that
    # PostgreSQL Row-Level Security applies to it.
    migrations_database_url: str | None = None
    db_app_role: str = "mercant_app"
    db_pool_size: int = 5
    db_max_overflow: int = 5
    db_pool_timeout_seconds: int = 10
    db_statement_timeout_ms: int = 10_000

    # --- Authentication -------------------------------------------------------------------
    auth_provider: Literal["mock", "cognito"] = "mock"
    mock_auth_secret: SecretStr = SecretStr(_LOCAL_ONLY_MOCK_SECRET)
    mock_token_ttl_seconds: int = 12 * 3600
    cognito_user_pool_id: str | None = None
    cognito_app_client_id: str | None = None

    # --- AWS integrations -------------------------------------------------------------------
    aws_region: str = "ap-south-1"  # Provisional (steering/tech.md)
    aws_endpoint_url: str | None = None  # local AWS emulator (Moto), server-side calls
    s3_public_endpoint_url: str | None = None  # host the *browser* uses for presigned URLs
    storage_backend: Literal["s3", "memory"] = "s3"
    s3_uploads_bucket: str = "mercant-local-uploads"
    queue_backend: Literal["sqs", "inline", "memory"] = "sqs"
    sqs_jobs_queue_url: str | None = None
    events_backend: Literal["eventbridge", "log", "memory"] = "log"
    eventbridge_bus_name: str = "mercant-local-events"
    email_backend: Literal["ses", "log", "memory"] = "log"
    email_from_address: str = "no-reply@mercant.local"

    # --- HTTP -------------------------------------------------------------------------------
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])
    max_request_body_bytes: int = 1_000_000

    # --- Domain limits ----------------------------------------------------------------------
    presigned_url_ttl_seconds: int = 300
    image_max_bytes: int = 5 * 1024 * 1024
    import_max_bytes: int = 5 * 1024 * 1024
    import_max_rows: int = 10_000
    idempotency_ttl_hours: int = 48
    export_ttl_days: int = 7
    max_page_size: int = 100

    @model_validator(mode="after")
    def _guard_production_settings(self) -> Settings:
        if self.environment in ("dev", "prod"):
            if self.auth_provider == "mock":
                raise ValueError("The mock identity provider is not allowed in AWS environments")
            if not (self.cognito_user_pool_id and self.cognito_app_client_id):
                raise ValueError("Cognito user pool and app client id are required")
            if self.storage_backend != "s3" or self.queue_backend != "sqs":
                raise ValueError("AWS environments must use S3 storage and SQS queues")
        return self

    @property
    def sqlalchemy_url(self) -> str:
        if self.database_url:
            return self.database_url
        password = quote_plus(self.db_password.get_secret_value())
        return (
            f"postgresql+psycopg://{quote_plus(self.db_user)}:{password}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}"
        )

    @property
    def is_local(self) -> bool:
        return self.environment in ("local", "test")

    @property
    def cognito_issuer(self) -> str:
        return f"https://cognito-idp.{self.aws_region}.amazonaws.com/{self.cognito_user_pool_id}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
