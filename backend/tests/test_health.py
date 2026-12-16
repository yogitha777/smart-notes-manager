from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings
from app.main import allowed_origins, app

client = TestClient(app)


def test_health_check() -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["app"] == "Personal Smart Notes Manager"


@pytest.mark.parametrize(
    "origin",
    [
        "http://localhost:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
    ],
)
def test_cors_allows_expected_development_origins_without_wildcard(origin: str) -> None:
    assert "*" not in allowed_origins

    preflight = client.options(
        "/api/health",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "GET",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers.get("access-control-allow-origin") == origin
    assert preflight.headers.get("access-control-allow-credentials") == "true"

    response = client.get("/api/health", headers={"Origin": origin})
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == origin


def test_cors_rejects_unlisted_origin() -> None:
    preflight = client.options(
        "/api/health",
        headers={
            "Origin": "https://untrusted.example.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert "access-control-allow-origin" not in preflight.headers


def test_settings_allowed_origins_preserves_existing_and_scopes_dev_ports() -> None:
    dev = Settings(
        ENVIRONMENT="development",
        FRONTEND_ORIGIN="http://localhost:5173/, http://localhost:3000",
    )
    assert dev.allowed_origins == [
        "http://localhost:5173",
        "http://localhost:3000",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
    ]

    prod = Settings(
        ENVIRONMENT="production",
        DATABASE_URL="postgresql://user:pass@localhost:5432/postgres",
        JWT_SECRET_KEY="A" * 48,
        FRONTEND_ORIGIN="https://notes.example.com/",
    )
    assert prod.allowed_origins == ["https://notes.example.com"]


def test_settings_env_file_resolves_to_backend_directory() -> None:
    expected_env_file = Path(__file__).resolve().parents[1] / ".env"
    assert Path(Settings.model_config["env_file"]).resolve() == expected_env_file.resolve()
