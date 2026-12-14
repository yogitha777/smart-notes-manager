from collections.abc import Generator
from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import Base, create_db_engine, get_db
from app.main import app as fastapi_app
import app.models  # noqa: F401 - register all ORM tables
from app.services.storage_service import (
    BaseStorageService,
    LocalPrivateStorageService,
    get_storage_service,
)


@pytest.fixture()
def db_session(tmp_path: Path) -> Generator[Session, None, None]:
    db_file = tmp_path / "test_smart_notes.db"
    engine = create_db_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def storage_service(tmp_path: Path) -> LocalPrivateStorageService:
    return LocalPrivateStorageService(tmp_path / "private_storage")


@pytest.fixture()
def client(
    db_session: Session, storage_service: LocalPrivateStorageService
) -> Generator[TestClient, None, None]:
    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    def _override_storage() -> BaseStorageService:
        return storage_service

    fastapi_app.dependency_overrides[get_db] = _override_get_db
    fastapi_app.dependency_overrides[get_storage_service] = _override_storage
    with TestClient(fastapi_app) as test_client:
        yield test_client
    fastapi_app.dependency_overrides.clear()
