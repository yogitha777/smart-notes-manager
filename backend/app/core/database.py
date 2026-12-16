from collections.abc import Generator

from sqlalchemy import create_engine, event, pool
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import Settings, get_settings


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""


def create_db_engine(
    database_url: str,
    settings: Settings | None = None,
    *,
    use_null_pool: bool = False,
    apply_timeouts: bool = True,
) -> Engine:
    """
    Create a SQLAlchemy engine configured for PostgreSQL (direct connections or
    Supabase Session Pooler on port 5432, where session-level statement_timeout
    and lock_timeout apply per connection, with prepare_threshold=None by default)
    or SQLite (local tests/dev).
    """
    is_sqlite = database_url.startswith("sqlite")
    kwargs: dict = {}

    if is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False}
        if use_null_pool:
            kwargs["poolclass"] = pool.NullPool
    else:
        active = settings or get_settings()
        kwargs["pool_pre_ping"] = True
        kwargs["connect_args"] = {
            "connect_timeout": active.DB_CONNECT_TIMEOUT,
            "prepare_threshold": active.DB_PREPARE_THRESHOLD,
        }
        if use_null_pool:
            kwargs["poolclass"] = pool.NullPool
        else:
            kwargs["pool_size"] = active.DB_POOL_SIZE
            kwargs["max_overflow"] = active.DB_MAX_OVERFLOW
            kwargs["pool_timeout"] = active.DB_POOL_TIMEOUT
            kwargs["pool_recycle"] = active.DB_POOL_RECYCLE

    db_engine = create_engine(database_url, **kwargs)

    if is_sqlite:
        @event.listens_for(db_engine, "connect")
        def _enable_sqlite_fk(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()
    elif apply_timeouts:
        active = settings or get_settings()
        statement_timeout_ms = int(active.DB_STATEMENT_TIMEOUT_MS)
        lock_timeout_ms = int(active.DB_LOCK_TIMEOUT_MS)
        if statement_timeout_ms > 0 or lock_timeout_ms > 0:
            @event.listens_for(db_engine, "connect")
            def _configure_postgres_timeouts(dbapi_connection, _connection_record) -> None:
                cursor = dbapi_connection.cursor()
                try:
                    if statement_timeout_ms > 0:
                        cursor.execute(f"SET statement_timeout = {statement_timeout_ms}")
                    if lock_timeout_ms > 0:
                        cursor.execute(f"SET lock_timeout = {lock_timeout_ms}")
                finally:
                    cursor.close()
                if not getattr(dbapi_connection, "autocommit", False):
                    dbapi_connection.commit()

    return db_engine


settings = get_settings()
engine = create_db_engine(settings.effective_database_url, settings=settings)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped SQLAlchemy database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
