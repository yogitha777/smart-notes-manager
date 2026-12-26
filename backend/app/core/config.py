from functools import lru_cache
from pathlib import Path
from urllib.parse import ParseResult, urlparse

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parents[2]
_DEV_ALLOWED_ORIGINS = (
    "http://localhost:5174",
    "http://127.0.0.1:5174",
)
_ALLOWED_JWT_ALGORITHMS = {"HS256", "HS384", "HS512"}
_INSECURE_JWT_MARKERS = (
    "dev-insecure-placeholder",
    "change_me",
    "changeme",
)


class Settings(BaseSettings):
    """Application settings loaded from environment variables or backend/.env."""

    model_config = SettingsConfigDict(
        env_file=_BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "Personal Smart Notes Manager"
    ENVIRONMENT: str = "development"
    DEBUG: bool = True
    FRONTEND_ORIGIN: str = "http://localhost:5173"

    # Database (Supabase PostgreSQL; falls back to local SQLite only in development)
    DATABASE_URL: str = ""
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 5
    DB_POOL_TIMEOUT: int = 15
    DB_POOL_RECYCLE: int = 300
    DB_CONNECT_TIMEOUT: int = 10
    DB_STATEMENT_TIMEOUT_MS: int = 30000
    DB_LOCK_TIMEOUT_MS: int = 10000
    DB_PREPARE_THRESHOLD: int | None = None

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
    SMTP_TIMEOUT_SECONDS: int = 10

    # Upload & PDF Limits
    MAX_UPLOAD_SIZE_MB: int = 20
    MAX_FILES_PER_UPLOAD: int = 20
    MAX_BATCH_UPLOAD_SIZE_MB: int = 100
    MAX_IMAGE_PIXELS: int = 25_000_000
    MAX_GENERATED_PDF_PAGES: int = 1000
    MAX_GENERATED_PDF_SIZE_MB: int = 45
    PDF_IMAGE_MAX_DIMENSION: int = 2000
    PDF_IMAGE_JPEG_QUALITY: int = 85
    LOCAL_STORAGE_DIR: str = ".local_private_storage"

    # Rate Limiting
    RATE_LIMIT_ENABLED: bool = True
    TRUST_PROXY_HEADERS: bool = False
    TRUSTED_PROXY_COUNT: int = 1
    RATE_LIMIT_LOGIN_IP_MAX: int = 15
    RATE_LIMIT_LOGIN_ACCOUNT_MAX: int = 8
    RATE_LIMIT_REGISTER_IP_MAX: int = 10
    RATE_LIMIT_REGISTER_ACCOUNT_MAX: int = 5
    RATE_LIMIT_FORGOT_PASSWORD_IP_MAX: int = 5
    RATE_LIMIT_FORGOT_PASSWORD_ACCOUNT_MAX: int = 3
    RATE_LIMIT_RESET_PASSWORD_IP_MAX: int = 10
    RATE_LIMIT_RESET_PASSWORD_TOKEN_MAX: int = 5
    RATE_LIMIT_CHANGE_PASSWORD_USER_MAX: int = 5
    RATE_LIMIT_CHANGE_PASSWORD_IP_MAX: int = 10
    RATE_LIMIT_USER_SEARCH_USER_MAX: int = 20
    RATE_LIMIT_USER_SEARCH_IP_MAX: int = 30
    RATE_LIMIT_SHARE_CREATE_USER_MAX: int = 30
    RATE_LIMIT_SHARE_CREATE_IP_MAX: int = 60

    @field_validator("DB_PREPARE_THRESHOLD", mode="before")
    @classmethod
    def _normalize_prepare_threshold(cls, value: object) -> object:
        if value is None:
            return None
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped or stripped.lower() in {"none", "null"}:
                return None
            return stripped
        return value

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
        if self.MAX_UPLOAD_SIZE_MB < 0:
            raise ValueError("MAX_UPLOAD_SIZE_MB must be non-negative.")
        if self.MAX_FILES_PER_UPLOAD <= 0:
            raise ValueError("MAX_FILES_PER_UPLOAD must be positive.")
        if self.MAX_BATCH_UPLOAD_SIZE_MB < 0:
            raise ValueError("MAX_BATCH_UPLOAD_SIZE_MB must be non-negative.")
        if self.MAX_IMAGE_PIXELS <= 0:
            raise ValueError("MAX_IMAGE_PIXELS must be positive.")
        if self.MAX_GENERATED_PDF_PAGES <= 0:
            raise ValueError("MAX_GENERATED_PDF_PAGES must be positive.")
        if self.MAX_GENERATED_PDF_SIZE_MB <= 0:
            raise ValueError("MAX_GENERATED_PDF_SIZE_MB must be positive.")
        if self.PDF_IMAGE_MAX_DIMENSION <= 0:
            raise ValueError("PDF_IMAGE_MAX_DIMENSION must be positive.")
        if not 1 <= self.PDF_IMAGE_JPEG_QUALITY <= 95:
            raise ValueError("PDF_IMAGE_JPEG_QUALITY must be between 1 and 95.")
        if self.SMTP_TIMEOUT_SECONDS <= 0:
            raise ValueError("SMTP_TIMEOUT_SECONDS must be positive.")
        if self.TRUSTED_PROXY_COUNT <= 0:
            raise ValueError("TRUSTED_PROXY_COUNT must be positive.")
        if self.DB_POOL_SIZE <= 0:
            raise ValueError("DB_POOL_SIZE must be positive.")
        if self.DB_MAX_OVERFLOW < 0:
            raise ValueError("DB_MAX_OVERFLOW must be non-negative.")
        if self.DB_POOL_TIMEOUT <= 0:
            raise ValueError("DB_POOL_TIMEOUT must be positive.")
        if self.DB_POOL_RECYCLE <= 0:
            raise ValueError("DB_POOL_RECYCLE must be positive.")
        if self.DB_CONNECT_TIMEOUT <= 0:
            raise ValueError("DB_CONNECT_TIMEOUT must be positive.")
        if self.DB_STATEMENT_TIMEOUT_MS < 0:
            raise ValueError("DB_STATEMENT_TIMEOUT_MS must be non-negative.")
        if self.DB_LOCK_TIMEOUT_MS < 0:
            raise ValueError("DB_LOCK_TIMEOUT_MS must be non-negative.")
        if self.DB_PREPARE_THRESHOLD is not None and self.DB_PREPARE_THRESHOLD < 0:
            raise ValueError("DB_PREPARE_THRESHOLD must be non-negative or null.")

        if not self.is_development:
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
        if self.is_development:
            return "sqlite:///./smart_notes_local.db"
        raise RuntimeError(
            "DATABASE_URL must be configured when ENVIRONMENT is not 'development'."
        )

    @property
    def is_postgres_configured(self) -> bool:
        raw = self.DATABASE_URL.strip()
        return raw.startswith("postgresql") or raw.startswith("postgres://")

    @property
    def is_development(self) -> bool:
        return self.ENVIRONMENT.strip().lower() == "development"

    @property
    def allowed_origins(self) -> list[str]:
        """Return deduplicated, normalized CORS allowed origins."""
        raw_origins = [
            origin.strip().rstrip("/")
            for origin in self.FRONTEND_ORIGIN.split(",")
            if origin.strip()
        ]
        if self.is_development:
            raw_origins.extend(_DEV_ALLOWED_ORIGINS)

        origins: list[str] = []
        for origin in raw_origins:
            if origin not in origins:
                origins.append(origin)
        return origins


_DISALLOWED_PROD_HOSTS = frozenset({"localhost", "127.0.0.1", "0.0.0.0", "::1"})


def _safe_urlparse(raw_url: str) -> ParseResult | None:
    """Parse a URL and validate IPv6 brackets/port syntax without raising ValueError."""
    try:
        parsed = urlparse(raw_url)
        _ = parsed.hostname
        _ = parsed.port
        return parsed
    except ValueError:
        return None


def validate_production_startup(settings: Settings) -> None:
    """
    Enforce strict production configuration invariants at application startup.
    Does nothing in development mode; raises RuntimeError with safe, secret-free
    error details when any non-development requirement fails.
    """
    if settings.is_development:
        return

    errors: list[str] = []

    def _add_error(message: str) -> None:
        if message not in errors:
            errors.append(message)

    if not settings.is_postgres_configured:
        _add_error(
            "DATABASE_URL must be a valid PostgreSQL connection string outside development."
        )

    supabase_url = settings.SUPABASE_URL.strip()
    parsed_supabase = _safe_urlparse(supabase_url) if supabase_url else None
    if (
        not supabase_url
        or parsed_supabase is None
        or parsed_supabase.scheme.lower() != "https"
        or not parsed_supabase.netloc
    ):
        _add_error("SUPABASE_URL must be a valid https:// URL outside development.")

    if not settings.SUPABASE_SERVICE_ROLE_KEY.strip():
        _add_error("SUPABASE_SERVICE_ROLE_KEY must be configured outside development.")

    if not settings.SUPABASE_STORAGE_BUCKET.strip():
        _add_error("SUPABASE_STORAGE_BUCKET must be configured outside development.")

    if settings.DEBUG:
        _add_error("DEBUG must be false outside development.")

    origins = settings.allowed_origins
    if not origins:
        _add_error(
            "FRONTEND_ORIGIN must define at least one allowed origin outside development."
        )
    else:
        for origin in origins:
            if "*" in origin:
                _add_error(
                    "Wildcard CORS origins ('*') are not permitted outside development."
                )
                continue
            parsed_origin = _safe_urlparse(origin)
            if parsed_origin is None:
                _add_error(
                    "All FRONTEND_ORIGIN entries must be valid https:// origins outside development."
                )
                continue
            hostname = (parsed_origin.hostname or "").lower()
            if parsed_origin.scheme.lower() != "https" or not parsed_origin.netloc:
                _add_error(
                    "All FRONTEND_ORIGIN entries must use https:// outside development."
                )
            elif (
                parsed_origin.username is not None
                or parsed_origin.password is not None
                or "@" in parsed_origin.netloc
            ):
                _add_error(
                    "FRONTEND_ORIGIN entries must not contain embedded userinfo outside development."
                )
            elif (
                parsed_origin.path not in ("", "/")
                or parsed_origin.params
                or parsed_origin.query
                or parsed_origin.fragment
            ):
                _add_error(
                    "FRONTEND_ORIGIN entries must not contain paths, query strings, or fragments outside development."
                )
            elif hostname in _DISALLOWED_PROD_HOSTS or hostname.endswith(".localhost"):
                _add_error(
                    "Localhost or loopback origins are not permitted in FRONTEND_ORIGIN outside development."
                )

    if errors:
        raise RuntimeError(
            "Invalid production configuration:\n- " + "\n- ".join(errors)
        )


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
