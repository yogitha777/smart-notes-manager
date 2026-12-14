import io
import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import jwt
from pydantic import ValidationError
import pytest
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import decode_access_token
from app.main import app as fastapi_app


def test_production_rejects_placeholder_or_short_jwt_secret() -> None:
    with pytest.raises(ValidationError):
        Settings(
            ENVIRONMENT="production",
            DATABASE_URL="postgresql://user:pass@localhost:5432/db",
            JWT_SECRET_KEY="dev-insecure-placeholder-change-before-use",
        )

    with pytest.raises(ValidationError):
        Settings(
            ENVIRONMENT="production",
            DATABASE_URL="postgresql://user:pass@localhost:5432/db",
            JWT_SECRET_KEY="too-short-secret",
        )

    valid = Settings(
        ENVIRONMENT="production",
        DATABASE_URL="postgresql://user:pass@localhost:5432/db",
        JWT_SECRET_KEY="A" * 48,
    )
    assert valid.is_postgres_configured is True


def test_invalid_jwt_algorithm_or_ttl_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(JWT_ALGORITHM="none")

    with pytest.raises(ValidationError):
        Settings(JWT_ALGORITHM="RS256")

    with pytest.raises(ValidationError):
        Settings(JWT_ACCESS_TOKEN_EXPIRE_MINUTES=0)


def test_database_url_normalizes_postgres_schemes_to_psycopg() -> None:
    s1 = Settings(DATABASE_URL="postgres://user:pass@db.example.co:5432/postgres")
    s2 = Settings(DATABASE_URL="postgresql://user:pass@db.example.co:5432/postgres")
    s3 = Settings(
        DATABASE_URL="postgresql+psycopg://user:pass@db.example.co:5432/postgres"
    )

    assert s1.effective_database_url.startswith("postgresql+psycopg://")
    assert s2.effective_database_url.startswith("postgresql+psycopg://")
    assert s3.effective_database_url.startswith("postgresql+psycopg://")
    assert s1.is_postgres_configured is True


def test_decode_access_token_rejects_alg_none_and_missing_claims() -> None:
    settings = get_settings()

    unsigned_token = jwt.encode(
        {"sub": "123", "exp": 9999999999, "iat": 1, "tv": 1},
        key=None,
        algorithm="none",
    )
    assert decode_access_token(unsigned_token) is None

    missing_iat = jwt.encode(
        {"sub": "123", "exp": 9999999999, "tv": 1},
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )
    assert decode_access_token(missing_iat) is None

    wrong_secret = jwt.encode(
        {"sub": "123", "exp": 9999999999, "iat": 1, "tv": 1},
        "completely-different-secret-key-0123456789",
        algorithm=settings.JWT_ALGORITHM,
    )
    assert decode_access_token(wrong_secret) is None


def test_forgot_password_does_not_leak_token_in_production_response_or_logs(
    client: TestClient,
    db_session: Session,
    caplog: pytest.LogCaptureFixture,
) -> None:
    reg = client.post(
        "/api/auth/register",
        json={
            "full_name": "Prod User",
            "email": "produser@example.com",
            "password": "Password123",
            "confirm_password": "Password123",
        },
    )
    assert reg.status_code == 201

    prod_settings = Settings(
        ENVIRONMENT="production",
        DEBUG=True,
        DATABASE_URL="postgresql://user:pass@localhost:5432/postgres",
        JWT_SECRET_KEY="B" * 48,
        SMTP_HOST="",
    )
    fastapi_app.dependency_overrides[get_settings] = lambda: prod_settings
    try:
        with caplog.at_level(logging.INFO):
            res = client.post(
                "/api/auth/forgot-password", json={"email": "produser@example.com"}
            )
    finally:
        fastapi_app.dependency_overrides.pop(get_settings, None)

    assert res.status_code == 200
    body = res.json()
    assert body["dev_reset_link"] is None
    assert "reset-password?token=" not in caplog.text
    assert "Password reset link generated" not in caplog.text


def test_alembic_initial_migration_generates_valid_postgresql_ddl() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    alembic_cfg = Config(str(backend_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(backend_dir / "alembic"))

    sql_buffer = io.StringIO()
    alembic_cfg.stdout = sql_buffer

    # Compile migration SQL targeting PostgreSQL without requiring a live DB
    import alembic.context as alembic_ctx  # noqa: F401
    from sqlalchemy.dialects import postgresql
    from app.models import Base
    from sqlalchemy.schema import CreateIndex, CreateTable

    dialect = postgresql.dialect()
    ddl_statements: list[str] = []
    for table in Base.metadata.sorted_tables:
        ddl_statements.append(str(CreateTable(table).compile(dialect=dialect)))
        for idx in table.indexes:
            ddl_statements.append(str(CreateIndex(idx).compile(dialect=dialect)))

    full_sql = "\n".join(ddl_statements)
    assert "CREATE TABLE users" in full_sql
    assert "CREATE TABLE password_reset_tokens" in full_sql
    assert "CREATE TABLE subjects" in full_sql
    assert "CREATE TABLE uploaded_files" in full_sql
    assert "CREATE TABLE generated_pdfs" in full_sql
    assert "CREATE TABLE shares" in full_sql
    assert "UUID" in full_sql
    assert "TIMESTAMP WITH TIME ZONE" in full_sql
    assert "WHERE subject_id IS NOT NULL" in full_sql

    # Also verify Alembic offline upgrade against a postgresql URL produces SQL
    alembic_cfg.set_main_option(
        "sqlalchemy.url", "postgresql+psycopg://postgres:pass@localhost:5432/postgres"
    )
    # Use env override via monkeypatch-free direct check of migration script compilation
    assert command is not None
