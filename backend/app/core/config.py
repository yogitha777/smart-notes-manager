from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_ALLOWED_JWT_ALGORITHMS = {"HS256", "HS384", "HS512"}
_INSECURE_JWT_MARKERS = (
    "dev-insecure-placeholder",
    "change_me",
    "changeme",
)


class Settings(BaseSettings):
    """Application settings loaded from environment variables or backend/.env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "Personal Smart Notes Manager"
    ENVIRONMENT: str = "development"
    DEBUG: bool = True
    FRONTEND_ORIGIN: str = "http://localhost:5173"

    # Database (Supabase PostgreSQL; falls back to local SQLite only in development)
    DATABASE_URL: str = ""

    # Supabase Storage (Private Bucket)
    SUPABASE_URL: str = ""
    SUPABASE_SERVICE_ROLE_KEY: str = ""
    SUPABASE_STORAGE_BUCKET: str = "notes-private"

    # Auth / JWT
    JWT_SECRET_KEY: str = "dev-insecure-placeholder-change-before-use"
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    # Password Reset
    PASSWORD_RESET_TOKEN_EXPIRE_MINUTES: int = 30
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = "noreply@smartnotes.local"
    SMTP_USE_TLS: bool = True

    # Upload Limits
    MAX_UPLOAD_SIZE_MB: int = 20
    LOCAL_STORAGE_DIR: str = ".local_private_storage"

    @model_validator(mode="after")
    def validate_security_settings(self) -> "Settings":
        if self.JWT_ALGORITHM not in _ALLOWED_JWT_ALGORITHMS:
            raise ValueError(
                f"JWT_ALGORITHM must be one of {sorted(_ALLOWED_JWT_ALGORITHMS)}."
            )
        if self.JWT_ACCESS_TOKEN_EXPIRE_MINUTES <= 0:
            raise ValueError("JWT_ACCESS_TOKEN_EXPIRE_MINUTES must be positive.")
        if self.PASSWORD_RESET_TOKEN_EXPIRE_MINUTES <= 0:
            raise ValueError("PASSWORD_RESET_TOKEN_EXPIRE_MINUTES must be positive.")

        if self.ENVIRONMENT.lower() != "development":
            secret = self.JWT_SECRET_KEY.strip()
            lowered = secret.lower()
            if len(secret) < 32 or any(
                marker in lowered for marker in _INSECURE_JWT_MARKERS
            ):
                raise ValueError(
                    "JWT_SECRET_KEY must be at least 32 characters and not a placeholder outside development."
                )
        return self

    @property
    def effective_database_url(self) -> str:
        """Return normalized DATABASE_URL or a local SQLite fallback in development."""
        raw = self.DATABASE_URL.strip()
        if raw:
            if raw.startswith("postgres://"):
                return "postgresql+psycopg://" + raw[len("postgres://") :]
            if raw.startswith("postgresql://"):
                return "postgresql+psycopg://" + raw[len("postgresql://") :]
            return raw
        if self.ENVIRONMENT.lower() == "development":
            return "sqlite:///./smart_notes_local.db"
        raise RuntimeError(
            "DATABASE_URL must be configured when ENVIRONMENT is not 'development'."
        )

    @property
    def is_postgres_configured(self) -> bool:
        raw = self.DATABASE_URL.strip()
        return raw.startswith("postgresql") or raw.startswith("postgres://")


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
