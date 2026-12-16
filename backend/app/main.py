from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import Settings, get_settings, validate_production_startup
from app.core.database import Base, create_db_engine, engine
from app.core.upload_guard import UploadBodyLimitMiddleware
from app.routes.auth import router as auth_router
from app.routes.dashboard import router as dashboard_router
from app.routes.files import router as files_router
from app.routes.pdfs import router as pdfs_router
from app.routes.shares import router as shares_router
from app.routes.subjects import router as subjects_router
from app.routes.users import router as users_router
from app.services.storage_service import StorageError


def create_app(app_settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    active_settings = app_settings or get_settings()
    docs_enabled = active_settings.DEBUG and active_settings.is_development

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        custom_engine = None
        try:
            if not active_settings.is_development:
                validate_production_startup(active_settings)
            elif not active_settings.is_postgres_configured:
                # Ensure local SQLite dev tables exist automatically in development mode.
                # For PostgreSQL (Supabase), run `alembic upgrade head`.
                import app.models  # noqa: F401

                if app_settings is None:
                    target_engine = engine
                else:
                    custom_engine = create_db_engine(
                        active_settings.effective_database_url,
                        settings=active_settings,
                    )
                    target_engine = custom_engine
                Base.metadata.create_all(bind=target_engine)
            yield
        finally:
            if custom_engine is not None:
                custom_engine.dispose()

    application = FastAPI(
        title=active_settings.APP_NAME,
        version="1.0.0",
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
        lifespan=lifespan,
    )

    @application.exception_handler(StorageError)
    def handle_storage_error(_request: Request, _exc: StorageError) -> JSONResponse:
        """Return a clean 503 JSON error without exposing internal paths or credentials."""
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "Private storage service is unavailable or not configured."},
        )

    application.add_middleware(UploadBodyLimitMiddleware, fastapi_app=application)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=active_settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(auth_router)
    application.include_router(users_router)
    application.include_router(dashboard_router)
    application.include_router(subjects_router)
    application.include_router(files_router)
    application.include_router(pdfs_router)
    application.include_router(shares_router)

    @application.get("/api/health", tags=["Health"])
    def health_check() -> dict:
        """Verify the backend service is running and report configuration readiness."""
        return {
            "status": "ok",
            "app": active_settings.APP_NAME,
            "environment": active_settings.ENVIRONMENT,
            "database_backend": (
                "postgresql" if active_settings.is_postgres_configured else "sqlite"
            ),
            "database_configured": active_settings.is_postgres_configured,
            "storage_configured": bool(
                active_settings.SUPABASE_URL
                and active_settings.SUPABASE_SERVICE_ROLE_KEY
            ),
        }

    return application


settings = get_settings()
allowed_origins = settings.allowed_origins
app = create_app()
