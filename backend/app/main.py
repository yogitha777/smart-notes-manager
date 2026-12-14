from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.core.database import Base, engine
from app.routes.auth import router as auth_router
from app.routes.dashboard import router as dashboard_router
from app.routes.files import router as files_router
from app.routes.pdfs import router as pdfs_router
from app.routes.shares import router as shares_router
from app.routes.subjects import router as subjects_router
from app.routes.users import router as users_router
from app.services.storage_service import StorageError

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Ensure local SQLite dev tables exist automatically in development mode.
    # For PostgreSQL (Supabase), run `alembic upgrade head`.
    if not settings.is_postgres_configured and settings.ENVIRONMENT.lower() == "development":
        import app.models  # noqa: F401

        Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    docs_url="/docs" if settings.DEBUG else None,
    redoc_url="/redoc" if settings.DEBUG else None,
    lifespan=lifespan,
)


@app.exception_handler(StorageError)
def handle_storage_error(_request: Request, _exc: StorageError) -> JSONResponse:
    """Return a clean 503 JSON error without exposing internal paths or credentials."""
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"detail": "Private storage service is unavailable or not configured."},
    )


allowed_origins = [
    origin.strip().rstrip("/")
    for origin in settings.FRONTEND_ORIGIN.split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(users_router)
app.include_router(dashboard_router)
app.include_router(subjects_router)
app.include_router(files_router)
app.include_router(pdfs_router)
app.include_router(shares_router)


@app.get("/api/health", tags=["Health"])
def health_check() -> dict:
    """Verify the backend service is running and report configuration readiness."""
    return {
        "status": "ok",
        "app": settings.APP_NAME,
        "environment": settings.ENVIRONMENT,
        "database_backend": "postgresql" if settings.is_postgres_configured else "sqlite",
        "database_configured": settings.is_postgres_configured,
        "storage_configured": bool(
            settings.SUPABASE_URL and settings.SUPABASE_SERVICE_ROLE_KEY
        ),
    }
