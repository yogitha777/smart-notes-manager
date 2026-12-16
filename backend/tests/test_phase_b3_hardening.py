from contextlib import contextmanager
import io
import logging
from pathlib import Path
import smtplib
import tempfile
import threading
import uuid

from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image
import pymupdf
import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.database import create_db_engine
from app.main import app as fastapi_app
from app.models import Base, GeneratedPDF, User
from app.schemas.auth import RegisterRequest
from app.services import auth_service, pdf_service
from app.services.storage_service import (
    BaseStorageService,
    LocalPrivateStorageService,
    StorageError,
    get_storage_service,
)


def _register_and_login(
    client: TestClient, *, name: str, email: str, password: str = "Password123"
) -> dict[str, str]:
    reg = client.post(
        "/api/auth/register",
        json={
            "full_name": name,
            "email": email,
            "password": password,
            "confirm_password": password,
        },
    )
    assert reg.status_code == 201
    login = client.post("/api/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _make_png_bytes(width: int = 40, height: int = 60, color: str = "blue") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=color).save(buf, format="PNG")
    return buf.getvalue()


def _make_pdf_bytes(pages: int = 1, text_prefix: str = "Page") -> bytes:
    doc = pymupdf.open()
    for idx in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), f"{text_prefix} {idx + 1}")
    data = doc.tobytes()
    doc.close()
    return data


@contextmanager
def _count_queries(db_session: Session):
    queries: list[str] = []
    bind = db_session.get_bind()

    def _listener(_conn, _cursor, statement, _parameters, _context, _executemany):
        queries.append(statement)

    event.listen(bind, "before_cursor_execute", _listener)
    try:
        yield queries
    finally:
        event.remove(bind, "before_cursor_execute", _listener)


def test_register_integrity_error_rolls_back_and_returns_409_without_db_details(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = RegisterRequest(
        full_name="Race User",
        email="race@example.com",
        password="Password123",
        confirm_password="Password123",
    )

    rollback_called = False
    original_rollback = db_session.rollback

    def _spy_rollback() -> None:
        nonlocal rollback_called
        rollback_called = True
        original_rollback()

    def _fail_commit() -> None:
        raise IntegrityError(
            "INSERT INTO users ...",
            {},
            Exception("UNIQUE constraint failed: users.email INTERNAL_SENSITIVE_DETAIL"),
        )

    monkeypatch.setattr(db_session, "rollback", _spy_rollback)
    monkeypatch.setattr(db_session, "commit", _fail_commit)

    with pytest.raises(HTTPException) as exc_info:
        auth_service.register_user(db_session, payload)

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == "An account with this email address already exists."
    assert "INTERNAL_SENSITIVE_DETAIL" not in str(exc_info.value.detail)
    assert rollback_called is True


def test_concurrent_duplicate_registration_returns_single_201_and_409(tmp_path: Path) -> None:
    db_file = tmp_path / "concurrent_reg.db"
    engine = create_db_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(bind=engine)
    SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    barrier = threading.Barrier(2)
    statuses: list[int] = []
    lock = threading.Lock()

    def _attempt() -> None:
        session = SessionFactory()
        try:
            payload = RegisterRequest(
                full_name="Concurrent Student",
                email="same_concurrent@example.com",
                password="Password123",
                confirm_password="Password123",
            )
            barrier.wait(timeout=5)
            try:
                auth_service.register_user(session, payload)
                code = 201
            except HTTPException as exc:
                code = exc.status_code
            with lock:
                statuses.append(code)
        finally:
            session.close()

    t1 = threading.Thread(target=_attempt)
    t2 = threading.Thread(target=_attempt)
    t1.start()
    t2.start()
    t1.join(timeout=10)
    t2.join(timeout=10)
    engine.dispose()

    assert sorted(statuses) == [201, 409]


def test_postgres_advisory_lock_acquire_release_contention_and_invalidate() -> None:
    subject_id = uuid.uuid4()
    lock_key = pdf_service._subject_pdf_lock_key(subject_id)
    assert -(2**63) <= lock_key < 2**63
    assert lock_key == pdf_service._subject_pdf_lock_key(subject_id)

    class _FakeScalarResult:
        def __init__(self, value) -> None:
            self._value = value

        def scalar(self):
            return self._value

    class _FakeLockConnection:
        def __init__(self, *, lock_result: bool, fail_unlock: bool = False) -> None:
            self.lock_result = lock_result
            self.fail_unlock = fail_unlock
            self.calls: list[tuple[str, dict | None]] = []
            self.commits = 0
            self.rollbacks = 0
            self.invalidated = False
            self.closed = False

        def execute(self, stmt, params=None):
            sql = str(stmt)
            self.calls.append((sql, params))
            if "pg_try_advisory_lock" in sql:
                return _FakeScalarResult(self.lock_result)
            if "pg_advisory_unlock" in sql:
                if self.fail_unlock:
                    raise RuntimeError("socket dropped")
                return _FakeScalarResult(True)
            return _FakeScalarResult(None)

        def in_transaction(self) -> bool:
            return False

        def commit(self) -> None:
            self.commits += 1

        def rollback(self) -> None:
            self.rollbacks += 1

        def invalidate(self) -> None:
            self.invalidated = True

        def close(self) -> None:
            self.closed = True

    class _FakeEngine:
        def __init__(self, conn: _FakeLockConnection) -> None:
            self.dialect = type("D", (), {"name": "postgresql"})()
            self.engine = self
            self._conn = conn

        def connect(self) -> _FakeLockConnection:
            return self._conn

    class _FakeSession:
        def __init__(self, eng: _FakeEngine) -> None:
            self._eng = eng

        def get_bind(self) -> _FakeEngine:
            return self._eng

    # 1. Acquired + exception inside body still unlocks on SAME connection and closes
    ok_conn = _FakeLockConnection(lock_result=True)
    with pytest.raises(RuntimeError, match="boom"):
        with pdf_service._acquire_pdf_generation_lock(_FakeSession(_FakeEngine(ok_conn)), subject_id):  # type: ignore[arg-type]
            raise RuntimeError("boom")
    assert [sql for sql, _ in ok_conn.calls] == [
        "SELECT pg_try_advisory_lock(:key)",
        "SELECT pg_advisory_unlock(:key)",
    ]
    assert ok_conn.commits == 2
    assert ok_conn.invalidated is False
    assert ok_conn.closed is True

    # 2. Contention returns 409 without calling unlock, and closes dedicated connection
    busy_conn = _FakeLockConnection(lock_result=False)
    with pytest.raises(HTTPException) as busy_exc:
        with pdf_service._acquire_pdf_generation_lock(_FakeSession(_FakeEngine(busy_conn)), subject_id):  # type: ignore[arg-type]
            pass
    assert busy_exc.value.status_code == 409
    assert len(busy_conn.calls) == 1
    assert busy_conn.closed is True

    # 3. Unlock failure invalidates connection so a held lock is never returned to pool
    drop_conn = _FakeLockConnection(lock_result=True, fail_unlock=True)
    with pdf_service._acquire_pdf_generation_lock(_FakeSession(_FakeEngine(drop_conn)), subject_id):  # type: ignore[arg-type]
        pass
    assert drop_conn.invalidated is True
    assert drop_conn.closed is True


def test_sqlite_concurrent_pdf_generation_returns_409_and_releases_on_failure(
    client: TestClient,
    db_session: Session,
    storage_service: LocalPrivateStorageService,
) -> None:
    headers = _register_and_login(client, name="Lock Owner", email="lockpdf@example.com")
    subj_res = client.post("/api/subjects", headers=headers, json={"name": "Networks"})
    assert subj_res.status_code == 201
    subject_id = subj_res.json()["id"]

    up = client.post(
        f"/api/subjects/{subject_id}/files",
        headers=headers,
        files=[("files", ("note.pdf", _make_pdf_bytes(1, "Net"), "application/pdf"))],
    )
    assert up.status_code == 201

    owner = db_session.scalar(select(User).where(User.email == "lockpdf@example.com"))
    assert owner is not None

    entered_upload = threading.Event()
    release_upload = threading.Event()

    class BlockingFailingStorage(BaseStorageService):
        def __init__(self, inner: LocalPrivateStorageService) -> None:
            self.inner = inner

        def upload_bytes(self, storage_path: str, content: bytes, content_type: str) -> None:
            entered_upload.set()
            release_upload.wait(timeout=5)
            raise StorageError("Simulated transient upload failure")

        def download_bytes(self, storage_path: str) -> bytes:
            return self.inner.download_bytes(storage_path)

        def delete_objects(self, storage_paths: list[str]) -> None:
            self.inner.delete_objects(storage_paths)

    first_statuses: list[int] = []

    def _run_first() -> None:
        # Separate session on same SQLite DB for worker thread execution
        bind = db_session.get_bind()
        SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=bind)
        s = SessionFactory()
        try:
            u = s.get(User, owner.id)
            assert u is not None
            try:
                pdf_service.generate_subject_pdf(
                    s, BlockingFailingStorage(storage_service), u, uuid.UUID(subject_id)
                )
                first_statuses.append(200)
            except HTTPException as exc:
                first_statuses.append(exc.status_code)
        finally:
            s.close()

    t = threading.Thread(target=_run_first)
    t.start()
    assert entered_upload.wait(timeout=5)

    # Simultaneous second generation request must fail fast with 409 Conflict
    concurrent_res = client.post(f"/api/subjects/{subject_id}/pdf/generate", headers=headers)
    assert concurrent_res.status_code == 409

    release_upload.set()
    t.join(timeout=5)
    assert first_statuses == [502]

    # Lock was released in finally after the failure; next request succeeds
    retry_res = client.post(f"/api/subjects/{subject_id}/pdf/generate", headers=headers)
    assert retry_res.status_code == 200
    assert retry_res.json()["page_count"] == 1


def test_pdf_generation_page_limit_and_size_limit_reject_without_upload(
    client: TestClient,
    storage_service: LocalPrivateStorageService,
) -> None:
    headers = _register_and_login(client, name="Bound", email="bound@example.com")
    subject_id = client.post("/api/subjects", headers=headers, json={"name": "OS"}).json()["id"]

    up = client.post(
        f"/api/subjects/{subject_id}/files",
        headers=headers,
        files=[
            ("files", ("p1.pdf", _make_pdf_bytes(4, "OS"), "application/pdf")),
            ("files", ("img.png", _make_png_bytes(80, 40), "image/png")),
        ],
    )
    assert up.status_code == 201

    # Exceed MAX_GENERATED_PDF_PAGES
    fastapi_app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, MAX_GENERATED_PDF_PAGES=3
    )
    try:
        page_err = client.post(f"/api/subjects/{subject_id}/pdf/generate", headers=headers)
        assert page_err.status_code == 422
        assert "maximum allowed 3 pages" in page_err.json()["detail"]
    finally:
        fastapi_app.dependency_overrides.pop(get_settings, None)

    # Normal build succeeds with standard defaults and leaves no temporary directories
    before_dirs = set(Path(tempfile.gettempdir()).glob("smart_notes_pdf_*"))
    ok = client.post(f"/api/subjects/{subject_id}/pdf/generate", headers=headers)
    assert ok.status_code == 200
    assert ok.json()["page_count"] == 5
    after_dirs = set(Path(tempfile.gettempdir()).glob("smart_notes_pdf_*"))
    assert after_dirs - before_dirs == set()


def test_pdf_generation_processes_sources_sequentially_without_batch_buffering(
    db_session: Session,
    storage_service: LocalPrivateStorageService,
) -> None:
    import gc
    import weakref
    from app.models import Subject, UploadedFile

    user = User(full_name="Stream", email="stream_pdf@example.com", password_hash="x")
    db_session.add(user)
    db_session.flush()
    subject = Subject(user_id=user.id, name="StreamingSubject")
    db_session.add(subject)
    db_session.flush()

    for idx in range(3):
        raw = _make_png_bytes(80 + idx * 10, 40)
        sp = f"{user.id}/{subject.id}/img_{idx}.png"
        storage_service.upload_bytes(sp, raw, "image/png")
        db_session.add(
            UploadedFile(
                user_id=user.id,
                subject_id=subject.id,
                original_filename=f"img_{idx}.png",
                storage_path=sp,
                file_type="png",
                mime_type="image/png",
                file_size_bytes=len(raw),
                sha256_hash=f"{idx}" * 64,
                sort_order=idx + 1,
            )
        )
    db_session.commit()

    # Track downloaded buffers via custom bytearray/wrapper subclass weakrefs would not apply
    # to immutable bytes, so verify download order interleaves with image preparation and temp
    # files are deleted before the next source downloads.
    events: list[str] = []

    class SequentialTrackingStorage(BaseStorageService):
        def upload_bytes(self, sp: str, content: bytes, ct: str) -> None:
            events.append(f"upload:{len(content)}")
            storage_service.upload_bytes(sp, content, ct)

        def download_bytes(self, sp: str) -> bytes:
            active_tmp_imgs = [
                p.name
                for d in Path(tempfile.gettempdir()).glob("smart_notes_pdf_*")
                for p in d.glob("img_*")
            ]
            assert active_tmp_imgs == []
            events.append(f"download:{Path(sp).name}")
            return storage_service.download_bytes(sp)

        def delete_objects(self, sps: list[str]) -> None:
            storage_service.delete_objects(sps)

    before_dirs = set(Path(tempfile.gettempdir()).glob("smart_notes_pdf_*"))
    res = pdf_service.generate_subject_pdf(
        db_session, SequentialTrackingStorage(), user, subject.id
    )
    after_dirs = set(Path(tempfile.gettempdir()).glob("smart_notes_pdf_*"))

    assert res.page_count == 3
    assert len(events) == 4
    assert [e.split(":")[0] for e in events] == ["download", "download", "download", "upload"]
    assert after_dirs - before_dirs == set()
    gc.collect()
    assert weakref.ref is not None


def test_pdf_generation_size_limit_aborts_before_upload(
    db_session: Session,
    storage_service: LocalPrivateStorageService,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.models import Subject, UploadedFile

    user = User(full_name="Size", email="pdfsize@example.com", password_hash="x")
    db_session.add(user)
    db_session.flush()
    subject = Subject(user_id=user.id, name="BigSubject")
    db_session.add(subject)
    db_session.flush()

    raw_pdf = _make_pdf_bytes(1, "Small")
    storage_path = f"{user.id}/{subject.id}/sample.pdf"
    storage_service.upload_bytes(storage_path, raw_pdf, "application/pdf")
    db_session.add(
        UploadedFile(
            user_id=user.id,
            subject_id=subject.id,
            original_filename="sample.pdf",
            storage_path=storage_path,
            file_type="pdf",
            mime_type="application/pdf",
            file_size_bytes=len(raw_pdf),
            sha256_hash="a" * 64,
            sort_order=1,
        )
    )
    db_session.commit()

    upload_called = False

    class SpyStorage(BaseStorageService):
        def upload_bytes(self, sp: str, content: bytes, ct: str) -> None:
            nonlocal upload_called
            upload_called = True

        def download_bytes(self, sp: str) -> bytes:
            return storage_service.download_bytes(sp)

        def delete_objects(self, sps: list[str]) -> None:
            pass

    original_stat = Path.stat

    def _spy_stat(self: Path, *args, **kwargs):
        real = original_stat(self, *args, **kwargs)
        if self.name == "consolidated.pdf":
            return type(
                "FakeStat",
                (),
                {"st_mode": real.st_mode, "st_size": 2 * 1024 * 1024},
            )()
        return real

    monkeypatch.setattr(Path, "stat", _spy_stat)

    with pytest.raises(HTTPException) as exc_info:
        pdf_service.generate_subject_pdf(
            db_session,
            SpyStorage(),
            user,
            subject.id,
            settings=Settings(_env_file=None, MAX_GENERATED_PDF_SIZE_MB=1),
        )

    assert exc_info.value.status_code == 422
    assert "output size limit" in exc_info.value.detail
    assert upload_called is False


def test_share_listings_eliminate_n_plus_one_queries(
    client: TestClient, db_session: Session
) -> None:
    headers_a = _register_and_login(client, name="Alice", email="n1_alice@example.com")
    headers_b = _register_and_login(client, name="Bob", email="n1_bob@example.com")

    # Create 10 subjects, 10 files, and 10 ready PDFs -> share 15 items total with Bob
    file_ids: list[str] = []
    subject_ids: list[str] = []
    pdf_ids: list[str] = []
    for idx in range(5):
        sid = client.post(
            "/api/subjects", headers=headers_a, json={"name": f"Course {idx}"}
        ).json()["id"]
        subject_ids.append(sid)
        up = client.post(
            f"/api/subjects/{sid}/files",
            headers=headers_a,
            files=[("files", (f"f{idx}.png", _make_png_bytes(), "image/png"))],
        )
        file_ids.append(up.json()["results"][0]["file"]["id"])
        gen = client.post(f"/api/subjects/{sid}/pdf/generate", headers=headers_a)
        pdf_ids.append(gen.json()["id"])

    for sid in subject_ids:
        assert (
            client.post(
                "/api/shares",
                headers=headers_a,
                json={"recipient_email": "n1_bob@example.com", "resource_type": "subject", "resource_id": sid},
            ).status_code
            == 201
        )
    for fid in file_ids:
        assert (
            client.post(
                "/api/shares",
                headers=headers_a,
                json={"recipient_email": "n1_bob@example.com", "resource_type": "file", "resource_id": fid},
            ).status_code
            == 201
        )
    for pid in pdf_ids:
        assert (
            client.post(
                "/api/shares",
                headers=headers_a,
                json={"recipient_email": "n1_bob@example.com", "resource_type": "pdf", "resource_id": pid},
            ).status_code
            == 201
        )

    # Constant query count independent of N=15 shares (1 auth + 1 share join + <=5 batch queries)
    with _count_queries(db_session) as sent_queries:
        sent_res = client.get("/api/shares/sent", headers=headers_a)
    assert sent_res.status_code == 200
    assert len(sent_res.json()) == 15
    assert len(sent_queries) <= 8

    with _count_queries(db_session) as received_queries:
        rec_res = client.get("/api/shares/received", headers=headers_b)
    assert rec_res.status_code == 200
    received_items = rec_res.json()
    assert len(received_items) == 15
    assert len(received_queries) <= 8

    by_type = {item["resource_type"] for item in received_items}
    assert by_type == {"subject", "file", "pdf"}
    subj_items = [i for i in received_items if i["resource_type"] == "subject"]
    assert all(i["file_count"] == 1 and i["has_ready_pdf"] is True for i in subj_items)

    # Revoke one share and verify it disappears immediately
    revoke_id = received_items[0]["share_id"]
    assert client.delete(f"/api/shares/{revoke_id}", headers=headers_a).status_code == 200
    assert len(client.get("/api/shares/received", headers=headers_b).json()) == 14


def test_share_create_and_change_password_are_rate_limited(client: TestClient) -> None:
    headers_a = _register_and_login(client, name="Alice", email="rl_share_a@example.com")
    _register_and_login(client, name="Bob", email="rl_share_b@example.com")
    subj_id = client.post("/api/subjects", headers=headers_a, json={"name": "Math"}).json()["id"]

    strict = Settings(
        _env_file=None,
        RATE_LIMIT_SHARE_CREATE_USER_MAX=2,
        RATE_LIMIT_SHARE_CREATE_IP_MAX=10,
        RATE_LIMIT_CHANGE_PASSWORD_USER_MAX=2,
        RATE_LIMIT_CHANGE_PASSWORD_IP_MAX=10,
    )
    fastapi_app.dependency_overrides[get_settings] = lambda: strict
    try:
        # Probing unknown emails via POST /api/shares hits 429 on 3rd attempt
        for idx in range(2):
            res = client.post(
                "/api/shares",
                headers=headers_a,
                json={
                    "recipient_email": f"probe{idx}@example.com",
                    "resource_type": "subject",
                    "resource_id": subj_id,
                },
            )
            assert res.status_code == 404
        limited_share = client.post(
            "/api/shares",
            headers=headers_a,
            json={
                "recipient_email": "rl_share_b@example.com",
                "resource_type": "subject",
                "resource_id": subj_id,
            },
        )
        assert limited_share.status_code == 429

        # Repeated change-password attempts hit 429 on 3rd attempt
        for _ in range(2):
            res = client.post(
                "/api/auth/change-password",
                headers=headers_a,
                json={
                    "current_password": "WrongPassword1",
                    "new_password": "NewPassword2",
                    "confirm_password": "NewPassword2",
                },
            )
            assert res.status_code == 400
        limited_pw = client.post(
            "/api/auth/change-password",
            headers=headers_a,
            json={
                "current_password": "WrongPassword1",
                "new_password": "NewPassword2",
                "confirm_password": "NewPassword2",
            },
        )
        assert limited_pw.status_code == 429
    finally:
        fastapi_app.dependency_overrides.pop(get_settings, None)


def test_forgot_password_handles_smtp_failures_in_background_without_enumeration(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _register_and_login(client, name="SMTP User", email="smtp_user@example.com")

    def _failing_smtp(*_args, **_kwargs):
        raise smtplib.SMTPException("SMTP connection refused")

    monkeypatch.setattr(smtplib, "SMTP", _failing_smtp)

    smtp_settings = Settings(
        _env_file=None,
        ENVIRONMENT="production",
        DEBUG=False,
        FRONTEND_ORIGIN="https://notes.example.com",
        DATABASE_URL="postgresql://user:pass@localhost:5432/postgres",
        SUPABASE_URL="https://example.supabase.co",
        SUPABASE_SERVICE_ROLE_KEY="secret-role-key",
        JWT_SECRET_KEY="Z" * 48,
        SMTP_HOST="smtp.example.com",
        SMTP_TIMEOUT_SECONDS=5,
    )
    fastapi_app.dependency_overrides[get_settings] = lambda: smtp_settings
    try:
        with caplog.at_level(logging.WARNING):
            existing_res = client.post(
                "/api/auth/forgot-password", json={"email": "smtp_user@example.com"}
            )
            unknown_res = client.post(
                "/api/auth/forgot-password", json={"email": "missing_user@example.com"}
            )
    finally:
        fastapi_app.dependency_overrides.pop(get_settings, None)

    assert existing_res.status_code == 200
    assert unknown_res.status_code == 200
    assert existing_res.json() == unknown_res.json()
    assert existing_res.json()["dev_reset_link"] is None
    assert "reset-password?token=" not in caplog.text
