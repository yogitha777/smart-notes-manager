from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings, validate_production_startup
from app.main import create_app


def _make_valid_prod_settings(**overrides) -> Settings:
    params = {
        "_env_file": None,
        "ENVIRONMENT": "production",
        "DEBUG": False,
        "FRONTEND_ORIGIN": "https://notes.example.com",
        "DATABASE_URL": "postgresql+psycopg://postgres:SuperSecretDbPass99@db.example.supabase.co:5432/postgres?sslmode=require",
        "SUPABASE_URL": "https://example.supabase.co",
        "SUPABASE_SERVICE_ROLE_KEY": "super-secret-service-role-key-value",
        "SUPABASE_STORAGE_BUCKET": "notes-private",
        "JWT_SECRET_KEY": "S" * 48,
    }
    params.update(overrides)
    return Settings(**params)


def test_valid_production_configuration_boots_with_docs_disabled() -> None:
    prod = _make_valid_prod_settings()
    validate_production_startup(prod)

    prod_app = create_app(prod)
    with TestClient(prod_app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["environment"] == "production"
        assert health.json()["database_configured"] is True
        assert health.json()["storage_configured"] is True

        assert client.get("/docs").status_code == 404
        assert client.get("/redoc").status_code == 404
        assert client.get("/openapi.json").status_code == 404


@pytest.mark.parametrize(
    ("overrides", "expected_fragment"),
    [
        ({"SUPABASE_URL": ""}, "SUPABASE_URL"),
        ({"SUPABASE_URL": "http://example.supabase.co"}, "SUPABASE_URL"),
        ({"SUPABASE_SERVICE_ROLE_KEY": ""}, "SUPABASE_SERVICE_ROLE_KEY"),
        ({"SUPABASE_STORAGE_BUCKET": ""}, "SUPABASE_STORAGE_BUCKET"),
        ({"DATABASE_URL": "sqlite:///./prod.db"}, "PostgreSQL"),
        ({"DEBUG": True}, "DEBUG"),
        ({"FRONTEND_ORIGIN": "*"}, "Wildcard"),
        ({"FRONTEND_ORIGIN": "https://notes.example.com, *"}, "Wildcard"),
        ({"FRONTEND_ORIGIN": "https://*.example.com"}, "Wildcard"),
        ({"FRONTEND_ORIGIN": ""}, "at least one allowed origin"),
        ({"FRONTEND_ORIGIN": "http://localhost:5173"}, "https://"),
        ({"FRONTEND_ORIGIN": "https://localhost:5173"}, "Localhost"),
        ({"FRONTEND_ORIGIN": "https://127.0.0.1:5173"}, "Localhost"),
        ({"FRONTEND_ORIGIN": "http://notes.example.com"}, "https://"),
        ({"SUPABASE_URL": "https://[invalid"}, "SUPABASE_URL"),
        ({"SUPABASE_URL": "https://example.supabase.co:badport"}, "SUPABASE_URL"),
        ({"FRONTEND_ORIGIN": "https://[invalid"}, "valid https:// origins"),
        ({"FRONTEND_ORIGIN": "https://notes.example.com:badport"}, "valid https:// origins"),
        ({"FRONTEND_ORIGIN": "https://notes.example.com/subpath"}, "paths, query strings, or fragments"),
        ({"FRONTEND_ORIGIN": "https://notes.example.com?a=1"}, "paths, query strings, or fragments"),
        ({"FRONTEND_ORIGIN": "https://notes.example.com/?a=1"}, "paths, query strings, or fragments"),
        ({"FRONTEND_ORIGIN": "https://notes.example.com#frag"}, "paths, query strings, or fragments"),
        ({"FRONTEND_ORIGIN": "https://user:pass@notes.example.com"}, "embedded userinfo"),
    ],
)
def test_invalid_production_configuration_blocks_startup_without_leaking_secrets(
    overrides: dict, expected_fragment: str
) -> None:
    bad_settings = _make_valid_prod_settings(**overrides)

    with pytest.raises(RuntimeError) as exc_info:
        validate_production_startup(bad_settings)

    err_msg = str(exc_info.value)
    assert expected_fragment in err_msg
    assert "SuperSecretDbPass99" not in err_msg
    assert "super-secret-service-role-key-value" not in err_msg
    assert ("S" * 48) not in err_msg

    # Verify FastAPI lifespan also refuses startup and disables Swagger even if DEBUG=True
    bad_app = create_app(bad_settings)
    assert bad_app.docs_url is None
    assert bad_app.redoc_url is None
    assert bad_app.openapi_url is None
    with pytest.raises(RuntimeError):
        with TestClient(bad_app):
            pass


def test_development_configuration_compatibility_and_docs_availability(tmp_path) -> None:
    dev_with_docs = Settings(
        _env_file=None,
        ENVIRONMENT="development",
        DEBUG=True,
        DATABASE_URL=f"sqlite:///{tmp_path / 'dev_docs.db'}",
        FRONTEND_ORIGIN="http://localhost:5173",
    )
    validate_production_startup(dev_with_docs)
    assert dev_with_docs.allowed_origins == [
        "http://localhost:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
    ]

    dev_app = create_app(dev_with_docs)
    with TestClient(dev_app) as client:
        assert client.get("/docs").status_code == 200
        assert client.get("/redoc").status_code == 200
        assert client.get("/openapi.json").status_code == 200

    dev_no_docs = Settings(
        _env_file=None,
        ENVIRONMENT="development",
        DEBUG=False,
        DATABASE_URL=f"sqlite:///{tmp_path / 'dev_nodocs.db'}",
    )
    dev_nodocs_app = create_app(dev_no_docs)
    with TestClient(dev_nodocs_app) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/redoc").status_code == 404
        assert client.get("/openapi.json").status_code == 404


def test_environment_normalization_and_root_trailing_slash_origin(tmp_path) -> None:
    from app.services.storage_service import LocalPrivateStorageService, get_storage_service

    padded_dev = Settings(
        _env_file=None,
        ENVIRONMENT="  DeVeLoPmEnT  ",
        DEBUG=True,
        DATABASE_URL="",
    )
    assert padded_dev.is_development is True
    assert padded_dev.effective_database_url.startswith("sqlite:///")
    assert isinstance(get_storage_service(settings=padded_dev), LocalPrivateStorageService)
    validate_production_startup(padded_dev)

    # Multiple production origins including root trailing slash remain valid
    prod_multi = _make_valid_prod_settings(
        ENVIRONMENT="  Production ",
        FRONTEND_ORIGIN="https://notes.example.com/, https://app.notes.example.com",
    )
    assert prod_multi.is_development is False
    assert prod_multi.allowed_origins == [
        "https://notes.example.com",
        "https://app.notes.example.com",
    ]
    validate_production_startup(prod_multi)

    # Combined malformed SUPABASE_URL + FRONTEND_ORIGIN raises clean aggregated RuntimeError
    multi_bad = _make_valid_prod_settings(
        SUPABASE_URL="https://[invalid",
        FRONTEND_ORIGIN="https://[invalid, https://user:secret@notes.example.com",
    )
    with pytest.raises(RuntimeError) as exc_info:
        validate_production_startup(multi_bad)
    msg = str(exc_info.value)
    assert "SUPABASE_URL" in msg
    assert "valid https:// origins" in msg
    assert "embedded userinfo" in msg
    assert "secret" not in msg
