from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine as sa_create_engine
from sqlalchemy import pool, text

from app.core import database as db_module
from app.core.config import Settings
from app.core.database import create_db_engine


class _FakeCursor:
    def __init__(self, statements: list[str]) -> None:
        self._statements = statements
        self.closed = False

    def execute(self, sql: str) -> None:
        self._statements.append(sql)

    def close(self) -> None:
        self.closed = True


class _FakeDbapiConnection:
    def __init__(self, *, autocommit: bool = False) -> None:
        self.autocommit = autocommit
        self.statements: list[str] = []
        self.cursors: list[_FakeCursor] = []
        self.commit_calls = 0

    def cursor(self) -> _FakeCursor:
        cursor = _FakeCursor(self.statements)
        self.cursors.append(cursor)
        return cursor

    def commit(self) -> None:
        self.commit_calls += 1


def test_database_pool_and_timeout_defaults() -> None:
    settings = Settings(_env_file=None)

    assert settings.DB_POOL_SIZE == 5
    assert settings.DB_MAX_OVERFLOW == 5
    assert settings.DB_POOL_TIMEOUT == 15
    assert settings.DB_POOL_RECYCLE == 300
    assert settings.DB_CONNECT_TIMEOUT == 10
    assert settings.DB_STATEMENT_TIMEOUT_MS == 30000
    assert settings.DB_LOCK_TIMEOUT_MS == 10000
    assert settings.DB_PREPARE_THRESHOLD is None


@pytest.mark.parametrize(
    ("field", "bad_value"),
    [
        ("DB_POOL_SIZE", 0),
        ("DB_POOL_SIZE", -2),
        ("DB_MAX_OVERFLOW", -1),
        ("DB_POOL_TIMEOUT", 0),
        ("DB_POOL_RECYCLE", 0),
        ("DB_CONNECT_TIMEOUT", 0),
        ("DB_STATEMENT_TIMEOUT_MS", -1),
        ("DB_LOCK_TIMEOUT_MS", -1),
        ("DB_PREPARE_THRESHOLD", -1),
    ],
)
def test_invalid_database_pool_settings_rejected(field: str, bad_value: int) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: bad_value})


def test_valid_database_pool_boundary_values() -> None:
    settings = Settings(
        _env_file=None,
        DB_POOL_SIZE=1,
        DB_MAX_OVERFLOW=0,
        DB_POOL_TIMEOUT=1,
        DB_POOL_RECYCLE=60,
        DB_CONNECT_TIMEOUT=1,
        DB_STATEMENT_TIMEOUT_MS=0,
        DB_LOCK_TIMEOUT_MS=0,
        DB_PREPARE_THRESHOLD=0,
    )

    assert settings.DB_POOL_SIZE == 1
    assert settings.DB_MAX_OVERFLOW == 0
    assert settings.DB_STATEMENT_TIMEOUT_MS == 0
    assert settings.DB_LOCK_TIMEOUT_MS == 0
    assert settings.DB_PREPARE_THRESHOLD == 0


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        ("", None),
        ("   ", None),
        ("none", None),
        ("NONE", None),
        ("null", None),
        (" Null ", None),
        (0, 0),
        ("0", 0),
        (5, 5),
        ("5", 5),
    ],
)
def test_prepare_threshold_normalization(raw_value: object, expected: int | None) -> None:
    settings = Settings(_env_file=None, DB_PREPARE_THRESHOLD=raw_value)
    assert settings.DB_PREPARE_THRESHOLD == expected


def test_prepare_threshold_empty_env_file_entry_parses_as_none(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("DB_PREPARE_THRESHOLD=\n", encoding="utf-8")

    settings = Settings(_env_file=env_file)
    assert settings.DB_PREPARE_THRESHOLD is None


@pytest.mark.parametrize("bad_value", ["abc", "disabled", "1.5", "-1"])
def test_prepare_threshold_rejects_invalid_non_empty_values(bad_value: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, DB_PREPARE_THRESHOLD=bad_value)


def test_create_postgres_engine_applies_pool_and_connect_args(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict = {}

    def _spy_create_engine(url: str, **kwargs):
        captured["url"] = url
        captured["kwargs"] = kwargs
        return sa_create_engine(url, **kwargs)

    monkeypatch.setattr(db_module, "create_engine", _spy_create_engine)

    custom_settings = Settings(
        _env_file=None,
        DB_POOL_SIZE=4,
        DB_MAX_OVERFLOW=6,
        DB_POOL_TIMEOUT=20,
        DB_POOL_RECYCLE=240,
        DB_CONNECT_TIMEOUT=12,
        DB_PREPARE_THRESHOLD=None,
    )

    db_engine = create_db_engine(
        "postgresql+psycopg://postgres.ref:secret@aws-0-region.pooler.supabase.com:5432/postgres",
        settings=custom_settings,
    )
    try:
        kwargs = captured["kwargs"]
        assert kwargs["pool_pre_ping"] is True
        assert kwargs["pool_size"] == 4
        assert kwargs["max_overflow"] == 6
        assert kwargs["pool_timeout"] == 20
        assert kwargs["pool_recycle"] == 240
        assert kwargs["connect_args"] == {
            "connect_timeout": 12,
            "prepare_threshold": None,
        }
        assert isinstance(db_engine.pool, pool.QueuePool)
        assert db_engine.pool.size() == 4
        assert db_engine.pool._max_overflow == 6
        assert db_engine.pool._timeout == 20
        assert db_engine.pool._recycle == 240
    finally:
        db_engine.dispose()


def test_create_postgres_engine_null_pool_skips_pool_sizing_and_timeouts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict = {}

    def _spy_create_engine(url: str, **kwargs):
        captured["kwargs"] = kwargs
        return sa_create_engine(url, **kwargs)

    monkeypatch.setattr(db_module, "create_engine", _spy_create_engine)

    custom_settings = Settings(_env_file=None, DB_CONNECT_TIMEOUT=8)
    db_engine = create_db_engine(
        "postgresql+psycopg://postgres.ref:secret@aws-0-region.pooler.supabase.com:5432/postgres",
        settings=custom_settings,
        use_null_pool=True,
        apply_timeouts=False,
    )
    try:
        kwargs = captured["kwargs"]
        assert kwargs["poolclass"] is pool.NullPool
        assert kwargs["pool_pre_ping"] is True
        assert kwargs["connect_args"] == {
            "connect_timeout": 8,
            "prepare_threshold": None,
        }
        for omitted_key in ("pool_size", "max_overflow", "pool_timeout", "pool_recycle"):
            assert omitted_key not in kwargs
        assert isinstance(db_engine.pool, pool.NullPool)
        timeout_listeners = [
            fn
            for fn in db_engine.pool.dispatch.connect.listeners
            if getattr(fn, "__name__", "") == "_configure_postgres_timeouts"
        ]
        assert timeout_listeners == []
    finally:
        db_engine.dispose()


def test_postgres_connect_listener_sets_timeouts_and_commits_session() -> None:
    custom_settings = Settings(
        _env_file=None,
        DB_STATEMENT_TIMEOUT_MS=12000,
        DB_LOCK_TIMEOUT_MS=4000,
    )
    db_engine = create_db_engine(
        "postgresql+psycopg://postgres:secret@localhost:5432/notes",
        settings=custom_settings,
    )
    try:
        timeout_listeners = [
            fn
            for fn in db_engine.pool.dispatch.connect.listeners
            if getattr(fn, "__name__", "") == "_configure_postgres_timeouts"
        ]
        assert len(timeout_listeners) == 1
        listener = timeout_listeners[0]

        fake_conn = _FakeDbapiConnection(autocommit=False)
        listener(fake_conn, None)
        assert fake_conn.statements == [
            "SET statement_timeout = 12000",
            "SET lock_timeout = 4000",
        ]
        assert all(c.closed for c in fake_conn.cursors)
        assert fake_conn.commit_calls == 1

        fake_autocommit_conn = _FakeDbapiConnection(autocommit=True)
        listener(fake_autocommit_conn, None)
        assert fake_autocommit_conn.statements == [
            "SET statement_timeout = 12000",
            "SET lock_timeout = 4000",
        ]
        assert fake_autocommit_conn.commit_calls == 0
    finally:
        db_engine.dispose()


def test_postgres_zero_timeouts_skip_connect_listener() -> None:
    custom_settings = Settings(
        _env_file=None,
        DB_STATEMENT_TIMEOUT_MS=0,
        DB_LOCK_TIMEOUT_MS=0,
    )
    db_engine = create_db_engine(
        "postgresql+psycopg://postgres:secret@localhost:5432/notes",
        settings=custom_settings,
    )
    try:
        timeout_listeners = [
            fn
            for fn in db_engine.pool.dispatch.connect.listeners
            if getattr(fn, "__name__", "") == "_configure_postgres_timeouts"
        ]
        assert timeout_listeners == []
    finally:
        db_engine.dispose()


def test_sqlite_engine_preserves_foreign_keys_and_disposes(tmp_path: Path) -> None:
    db_path = tmp_path / "phase_b2_test.db"
    db_engine = create_db_engine(f"sqlite:///{db_path}")
    try:
        with db_engine.connect() as conn:
            fk_enabled = conn.execute(text("PRAGMA foreign_keys")).scalar_one()
        assert fk_enabled == 1
    finally:
        db_engine.dispose()


def test_alembic_env_configures_null_pool_and_disposes_engine() -> None:
    alembic_env_path = Path(__file__).resolve().parents[1] / "alembic" / "env.py"
    source = alembic_env_path.read_text(encoding="utf-8")

    assert "use_null_pool=True" in source
    assert "apply_timeouts=False" in source
    assert "try:" in source
    assert "finally:" in source
    assert "connectable.dispose()" in source
