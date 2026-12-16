"""
Application configuration loaded from environment variables.

Uses pydantic-settings to provide type-safe, validated configuration
with automatic .env file loading.
"""

from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

INSECURE_JWT_SECRETS = frozenset(
    {
        "CHANGE_ME_TO_A_RANDOM_SECRET_KEY_WITH_AT_LEAST_32_BYTES",
        "CHANGE_ME_TO_A_RANDOM_SECRET",
        "CHANGE_THIS_TO_A_SECURE_SECRET_IN_PRODUCTION",
        "insecure_development_secret_change_in_production",
    }
)


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env file."""

    model_config = SettingsConfigDict(
        env_file=(".env", "backend/.env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    # ---- Application ----
    app_name: str = "API Sentinel"
    app_version: str = "1.0.0"
    debug: bool = False

    # ---- Database ----
    database_url: str = "postgresql://sentinel:sentinel@localhost:5432/api_sentinel"

    # ---- Redis ----
    redis_url: str = "redis://localhost:6379/0"

    # ---- JWT Authentication ----
    jwt_secret_key: str = "CHANGE_ME_TO_A_RANDOM_SECRET_KEY_WITH_AT_LEAST_32_BYTES"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7

    # ---- CORS ----
    cors_origins: str = "http://localhost:5173,http://localhost:3000"

    @property
    def cors_origin_list(self) -> list[str]:
        """Parse comma-separated CORS origins into a list."""
        return [origin.strip() for origin in self.cors_origins.split(",")]

    # ---- Monitoring Defaults ----
    default_check_interval_seconds: int = 60
    default_check_timeout_seconds: int = 30
    incident_threshold_failures: int = 3
    incident_recovery_threshold: int = 3

    # ---- Background Scheduler & Distributed Workers ----
    scheduler_enabled: bool = True
    scheduler_mode: Literal["in_process", "worker", "disabled"] = "in_process"
    scheduler_interval_seconds: int = 10

    # ---- Rate Limiting ----
    rate_limit_backend: Literal["memory", "redis"] = "memory"

    # ---- Security & Network Hardening ----
    allow_private_targets: bool = False
    trust_proxy_headers: bool = False

    # ---- Observability & Data Retention ----
    log_format: Literal["text", "json"] = "text"
    log_level: str = "INFO"
    otel_enabled: bool = True
    otel_exporter_otlp_endpoint: str | None = None
    check_retention_days: int = 90

    def validate_security_settings(self) -> None:
        """
        Refuse to boot in non-debug/production mode if JWT_SECRET_KEY is a known
        insecure placeholder or shorter than 32 characters.
        """
        if self.debug:
            return

        secret = self.jwt_secret_key.strip()
        if (
            len(secret) < 32
            or secret in INSECURE_JWT_SECRETS
            or secret.startswith("CHANGE_ME")
            or secret.startswith("CHANGE_THIS")
        ):
            raise RuntimeError(
                "Refusing to start with an insecure JWT_SECRET_KEY when DEBUG=false. "
                "Set a strong random JWT_SECRET_KEY (>= 32 characters) in the environment."
            )


# Singleton instance — import this throughout the application
settings = Settings()
