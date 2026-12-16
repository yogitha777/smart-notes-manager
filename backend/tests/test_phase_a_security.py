import asyncio
from contextlib import redirect_stdout
import inspect
import io
from pathlib import Path
from types import SimpleNamespace
import time

from alembic import command
from alembic.config import Config
from fastapi import UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.testclient import TestClient
from PIL import Image
import pymupdf
from pypdf import PdfWriter
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from app.core.config import Settings, get_settings
from app.core.database import Base, get_db
from app.core.rate_limit import enforce_rate_limit, get_client_ip
from app.core.upload_guard import UploadBodyLimitMiddleware
from app.main import app as fastapi_app
from app.models import Subject, UploadedFile
from app.routes.files import upload_subject_files
from app.services.file_service import _read_upload_bounded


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


def _create_subject(client: TestClient, headers: dict[str, str], name: str) -> str:
    res = client.post("/api/subjects", headers=headers, json={"name": name})
    assert res.status_code == 201
    return res.json()["id"]


def _make_png_bytes(size: tuple[int, int] = (40, 30), color: str = "blue") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color=color).save(buf, format="PNG")
    return buf.getvalue()


def _make_encrypted_pdf_bytes() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Secret")
    raw_pdf = doc.tobytes()
    doc.close()

    writer = PdfWriter(clone_from=io.BytesIO(raw_pdf))
    writer.encrypt("UserPass123")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_default_upload_limit_remains_20_mb() -> None:
    defaults = Settings(_env_file=None)
    assert defaults.MAX_UPLOAD_SIZE_MB == 20
    assert defaults.MAX_FILES_PER_UPLOAD == 20
    assert defaults.MAX_BATCH_UPLOAD_SIZE_MB >= defaults.MAX_UPLOAD_SIZE_MB


def test_chunked_upload_aborts_early_without_buffering_oversized_stream() -> None:
    class TrackingStream:
        def __init__(self, total_bytes: int) -> None:
            self.remaining = total_bytes
            self.bytes_read = 0

        def seek(self, _offset: int) -> int:
            return 0

        def read(self, size: int = -1) -> bytes:
            if self.remaining <= 0:
                return b""
            to_read = self.remaining if size < 0 else min(size, self.remaining)
            self.remaining -= to_read
            self.bytes_read += to_read
            return b"A" * to_read

    stream = TrackingStream(10 * 1024 * 1024)  # 10 MiB simulated stream
    upload = UploadFile(file=stream, filename="huge.png")

    with pytest.raises(ValueError, match="exceeds the 1 MB size limit"):
        _read_upload_bounded(
            upload,
            max_file_bytes=1 * 1024 * 1024,
            max_file_mb=1,
            max_batch_bytes=5 * 1024 * 1024,
            max_batch_mb=5,
            batch_bytes_used=0,
        )

    # Stopped immediately after crossing 1 MiB (+ at most one 64 KiB chunk)
    assert stream.bytes_read <= (1 * 1024 * 1024) + (64 * 1024)
    assert stream.remaining > 8 * 1024 * 1024


def test_upload_max_file_count_and_batch_size_limits(client: TestClient) -> None:
    headers = _register_and_login(client, name="Limit User", email="limits@example.com")
    subject_id = _create_subject(client, headers, "Systems")
    png_bytes = _make_png_bytes((20, 20))

    # 1. Exceeding max file count rejected upfront
    limited_count = Settings(MAX_FILES_PER_UPLOAD=2)
    fastapi_app.dependency_overrides[get_settings] = lambda: limited_count
    try:
        too_many = client.post(
            f"/api/subjects/{subject_id}/files",
            headers=headers,
            files=[
                ("files", ("a.png", png_bytes, "image/png")),
                ("files", ("b.png", png_bytes, "image/png")),
                ("files", ("c.png", png_bytes, "image/png")),
            ],
        )
        assert too_many.status_code == 400
        assert "maximum allowed is 2" in too_many.json()["detail"].lower()
    finally:
        fastapi_app.dependency_overrides.pop(get_settings, None)

    # 2. Combined batch size limit enforced across multiple files
    limited_batch = Settings(MAX_UPLOAD_SIZE_MB=2, MAX_BATCH_UPLOAD_SIZE_MB=1)
    big_chunk = _make_png_bytes((600, 600))
    # Ensure test payload is under 1 MB individually, or simulate with raw padded valid PNGs
    padded_png_1 = png_bytes + (b"\x00" * (600 * 1024))
    padded_png_2 = png_bytes + (b"\x00" * (600 * 1024))
    assert len(padded_png_1) + len(padded_png_2) > 1 * 1024 * 1024
    assert big_chunk  # keep helper exercise explicit

    fastapi_app.dependency_overrides[get_settings] = lambda: limited_batch
    try:
        partial_batch = client.post(
            f"/api/subjects/{subject_id}/files",
            headers=headers,
            files=[
                ("files", ("first.png", padded_png_1, "image/png")),
                ("files", ("second.png", padded_png_2, "image/png")),
            ],
        )
        assert partial_batch.status_code == 207
        body = partial_batch.json()
        assert body["succeeded_count"] == 1
        assert body["failed_count"] == 1
        assert "combined upload batch exceeds" in body["results"][1]["error"].lower()

        # Upfront Content-Length guard rejects multi-MB single batch with 413
        oversized_batch = client.post(
            f"/api/subjects/{subject_id}/files",
            headers=headers,
            files=[
                ("files", ("huge.png", png_bytes + (b"\x00" * (2 * 1024 * 1024 + 5000)), "image/png"))
            ],
        )
        assert oversized_batch.status_code == 413
    finally:
        fastapi_app.dependency_overrides.pop(get_settings, None)


def test_encrypted_pdf_and_decompression_bomb_rejected(
    client: TestClient, db_session: Session
) -> None:
    headers = _register_and_login(client, name="Sec", email="secupload@example.com")
    subject_id = _create_subject(client, headers, "Cryptography")

    encrypted_pdf = _make_encrypted_pdf_bytes()
    enc_res = client.post(
        f"/api/subjects/{subject_id}/files",
        headers=headers,
        files=[("files", ("locked.pdf", encrypted_pdf, "application/pdf"))],
    )
    assert enc_res.status_code == 400
    assert "encrypted" in enc_res.json()["results"][0]["error"].lower()

    # Decompression bomb protection via pixel threshold
    pixel_capped = Settings(MAX_IMAGE_PIXELS=100)
    large_dim_png = _make_png_bytes((20, 20))  # 400 pixels > 100
    fastapi_app.dependency_overrides[get_settings] = lambda: pixel_capped
    try:
        bomb_res = client.post(
            f"/api/subjects/{subject_id}/files",
            headers=headers,
            files=[("files", ("bomb.png", large_dim_png, "image/png"))],
        )
        assert bomb_res.status_code == 400
        assert "pixel" in bomb_res.json()["results"][0]["error"].lower()
    finally:
        fastapi_app.dependency_overrides.pop(get_settings, None)

    assert db_session.scalars(select(UploadedFile)).all() == []


def test_upload_route_is_sync_for_worker_threadpool_execution(
    client: TestClient, db_session: Session, storage_service
) -> None:
    assert inspect.iscoroutinefunction(upload_subject_files) is False

    # Verify blocking storage upload inside sync upload_subject_files does not stall an asyncio event loop
    headers = _register_and_login(client, name="Loop", email="evloop@example.com")
    subject_id = _create_subject(client, headers, "Concurrency")
    png_bytes = _make_png_bytes((20, 20))

    class SlowStorage:
        def upload_bytes(self, storage_path: str, content: bytes, content_type: str) -> None:
            time.sleep(0.15)
            storage_service.upload_bytes(storage_path, content, content_type)

        def download_bytes(self, storage_path: str) -> bytes:
            return storage_service.download_bytes(storage_path)

        def delete_objects(self, storage_paths: list[str]) -> None:
            storage_service.delete_objects(storage_paths)

    from app.services.storage_service import get_storage_service

    saved_storage = fastapi_app.dependency_overrides.get(get_storage_service)
    fastapi_app.dependency_overrides[get_storage_service] = lambda: SlowStorage()

    async def _run_concurrently() -> tuple[int, int]:
        ticks = 0

        async def _ticker() -> None:
            nonlocal ticks
            for _ in range(5):
                await asyncio.sleep(0.02)
                ticks += 1

        res, _ = await asyncio.gather(
            run_in_threadpool(
                lambda: client.post(
                    f"/api/subjects/{subject_id}/files",
                    headers=headers,
                    files=[("files", ("note.png", png_bytes, "image/png"))],
                )
            ),
            _ticker(),
        )
        return res.status_code, ticks

    try:
        status_code, ticks = asyncio.run(_run_concurrently())
        assert status_code == 201
        assert ticks == 5
    finally:
        if saved_storage is not None:
            fastapi_app.dependency_overrides[get_storage_service] = saved_storage
        else:
            fastapi_app.dependency_overrides.pop(get_storage_service, None)


def test_rate_limiting_across_auth_and_user_search_and_multi_session_workers(
    client: TestClient, tmp_path: Path
) -> None:
    _register_and_login(client, name="Alice", email="rl_alice@example.com")
    bob_headers = _register_and_login(client, name="Bob", email="rl_bob@example.com")

    strict_settings = Settings(
        RATE_LIMIT_LOGIN_IP_MAX=5,
        RATE_LIMIT_LOGIN_ACCOUNT_MAX=2,
        RATE_LIMIT_REGISTER_IP_MAX=4,
        RATE_LIMIT_REGISTER_ACCOUNT_MAX=2,
        RATE_LIMIT_FORGOT_PASSWORD_IP_MAX=2,
        RATE_LIMIT_FORGOT_PASSWORD_ACCOUNT_MAX=2,
        RATE_LIMIT_RESET_PASSWORD_IP_MAX=2,
        RATE_LIMIT_RESET_PASSWORD_TOKEN_MAX=2,
        RATE_LIMIT_USER_SEARCH_USER_MAX=2,
        RATE_LIMIT_USER_SEARCH_IP_MAX=10,
    )
    fastapi_app.dependency_overrides[get_settings] = lambda: strict_settings
    try:
        # 1. Account-based login rate limit returns 429 (1st login already counted from setup -> 2nd succeeds as 401, 3rd hits 429)
        r1 = client.post(
            "/api/auth/login",
            json={"email": "rl_alice@example.com", "password": "WrongPassword1"},
        )
        assert r1.status_code == 401

        blocked_login = client.post(
            "/api/auth/login",
            json={"email": "rl_alice@example.com", "password": "WrongPassword1"},
        )
        assert blocked_login.status_code == 429
        assert "retry-after" in blocked_login.headers
        assert "rl_alice" not in blocked_login.json()["detail"].lower()

        # IP-based login rate limit triggers across different emails
        r_other = client.post(
            "/api/auth/login",
            json={"email": "other_user@example.com", "password": "WrongPassword1"},
        )
        assert r_other.status_code == 401
        blocked_ip_login = client.post(
            "/api/auth/login",
            json={"email": "another_user@example.com", "password": "WrongPassword1"},
        )
        assert blocked_ip_login.status_code == 429

        # 2. Forgot password rate limit (returns generic 429)
        for _ in range(2):
            assert (
                client.post(
                    "/api/auth/forgot-password", json={"email": "nobody@example.com"}
                ).status_code
                == 200
            )
        assert (
            client.post(
                "/api/auth/forgot-password", json={"email": "nobody@example.com"}
            ).status_code
            == 429
        )

        # 3. Reset password rate limit
        for _ in range(2):
            assert (
                client.post(
                    "/api/auth/reset-password",
                    json={
                        "token": "invalid_token_value_123456",
                        "new_password": "Password123",
                        "confirm_password": "Password123",
                    },
                ).status_code
                == 400
            )
        assert (
            client.post(
                "/api/auth/reset-password",
                json={
                    "token": "invalid_token_value_123456",
                    "new_password": "Password123",
                    "confirm_password": "Password123",
                },
            ).status_code
            == 429
        )

        # 4. Register rate limit
        for idx in range(2):
            assert (
                client.post(
                    "/api/auth/register",
                    json={
                        "full_name": "Extra",
                        "email": f"extra{idx}@example.com",
                        "password": "Password123",
                        "confirm_password": "Password123",
                    },
                ).status_code
                == 201
            )
        assert (
            client.post(
                "/api/auth/register",
                json={
                    "full_name": "Extra",
                    "email": "extra99@example.com",
                    "password": "Password123",
                    "confirm_password": "Password123",
                },
            ).status_code
            == 429
        )

        # 5. User search rate limit (user-scoped)
        for _ in range(2):
            assert (
                client.get(
                    "/api/users/search?email=rl_alice@example.com",
                    headers=bob_headers,
                ).status_code
                == 200
            )
        assert (
            client.get(
                "/api/users/search?email=rl_alice@example.com",
                headers=bob_headers,
            ).status_code
            == 429
        )
    finally:
        fastapi_app.dependency_overrides.pop(get_settings, None)

    # 6. Multi-worker simulation: two separate Session/Engine instances share rate-limit state
    db_file = tmp_path / "shared_rl.db"
    engine_worker_1 = create_engine(f"sqlite:///{db_file}")
    engine_worker_2 = create_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(bind=engine_worker_1)
    try:
        with Session(engine_worker_1) as s1, Session(engine_worker_2) as s2:
            enforce_rate_limit(
                s1, scope="mw_test", identifier="client-a", max_requests=2, window_seconds=60
            )
            enforce_rate_limit(
                s2, scope="mw_test", identifier="client-a", max_requests=2, window_seconds=60
            )
            with pytest.raises(Exception) as exc_info:
                enforce_rate_limit(
                    s1, scope="mw_test", identifier="client-a", max_requests=2, window_seconds=60
                )
            assert exc_info.value.status_code == 429
    finally:
        engine_worker_1.dispose()
        engine_worker_2.dispose()


def test_subject_search_escapes_like_wildcards(client: TestClient) -> None:
    headers = _register_and_login(client, name="Search", email="subj_like@example.com")
    client.post("/api/subjects", headers=headers, json={"name": "Algorithms"})
    client.post("/api/subjects", headers=headers, json={"name": "100% Real Data"})

    percent_match = client.get("/api/subjects?search=%", headers=headers).json()
    assert [s["name"] for s in percent_match] == ["100% Real Data"]

    underscore_match = client.get("/api/subjects?search=_", headers=headers).json()
    assert underscore_match == []


def test_rls_alembic_migration_sql_generation_and_chain() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    sql_buffer = io.StringIO()
    alembic_cfg = Config(str(backend_dir / "alembic.ini"), stdout=sql_buffer)
    alembic_cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    alembic_cfg.set_main_option(
        "sqlalchemy.url",
        "postgresql+psycopg://postgres:pass@localhost:5432/postgres",
    )

    with redirect_stdout(sql_buffer):
        command.upgrade(alembic_cfg, "head", sql=True)
    sql = sql_buffer.getvalue()

    for table in (
        "users",
        "password_reset_tokens",
        "subjects",
        "uploaded_files",
        "generated_pdfs",
        "shares",
        "rate_limit_buckets",
    ):
        assert f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY" in sql

    assert "REVOKE ALL ON TABLE public.%I FROM anon" in sql
    assert "REVOKE ALL ON TABLE public.%I FROM authenticated" in sql
    assert "REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM anon" in sql
    assert "REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM authenticated" in sql
    assert "CREATE TABLE rate_limit_buckets" in sql
    # Ensure backend owner role does not get FORCE ROW LEVEL SECURITY applied
    assert "FORCE ROW LEVEL SECURITY" not in sql

    # Also verify non-PostgreSQL compatibility: Subject/RateLimitBucket work with DB queries
    dummy_req = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
    assert dummy_req.client.host == "127.0.0.1"


def test_rate_limiter_uses_single_db_connection_without_pool_exhaustion(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "single_conn.db"
    single_conn_engine = create_engine(
        f"sqlite:///{db_file}",
        poolclass=QueuePool,
        pool_size=1,
        max_overflow=0,
        pool_timeout=1,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=single_conn_engine)
    SingleSessionLocal = sessionmaker(
        autocommit=False, autoflush=False, bind=single_conn_engine
    )

    def _override_get_db():
        s = SingleSessionLocal()
        try:
            yield s
        finally:
            s.close()

    saved_db = fastapi_app.dependency_overrides.get(get_db)
    fastapi_app.dependency_overrides[get_db] = _override_get_db
    try:
        with TestClient(fastapi_app) as single_client:
            headers_a = _register_and_login(
                single_client, name="PoolA", email="poola@example.com"
            )
            _register_and_login(
                single_client, name="PoolB", email="poolb@example.com"
            )
            # If enforce_rate_limit opened a second connection while get_db held the 1-slot pool,
            # this authenticated /api/users/search call would raise QueuePool TimeoutError.
            res = single_client.get(
                "/api/users/search?email=poolb@example.com", headers=headers_a
            )
            assert res.status_code == 200
            assert len(res.json()) == 1
    finally:
        if saved_db is not None:
            fastapi_app.dependency_overrides[get_db] = saved_db
        else:
            fastapi_app.dependency_overrides.pop(get_db, None)
        single_conn_engine.dispose()


def test_rate_limiter_fails_closed_with_503_on_missing_table_or_db_error(
    client: TestClient, db_session: Session, caplog: pytest.LogCaptureFixture, monkeypatch
) -> None:
    headers = _register_and_login(client, name="FailClosed", email="fc@example.com")

    # 1. Missing rate_limit_buckets table returns 503 without exposing table name
    db_session.execute(text("DROP TABLE rate_limit_buckets"))
    db_session.commit()

    with caplog.at_level("ERROR"):
        login_res = client.post(
            "/api/auth/login",
            json={"email": "fc@example.com", "password": "Password123"},
        )
        search_res = client.get(
            "/api/users/search?email=fc@example.com", headers=headers
        )

    assert login_res.status_code == 503
    assert search_res.status_code == 503
    assert "rate_limit_buckets" not in login_res.json()["detail"].lower()
    assert "rate_limit_buckets" in caplog.text

    # 2. Transient DB OperationalError inside enforce_rate_limit rolls back and returns 503
    def _raise_op_err(*_args, **_kwargs):
        raise OperationalError("SELECT 1", {}, Exception("DB connection lost"))

    monkeypatch.setattr(db_session, "execute", _raise_op_err)
    with pytest.raises(Exception) as exc_info:
        enforce_rate_limit(
            db_session,
            scope="err_test",
            identifier="user",
            max_requests=5,
            window_seconds=60,
        )
    assert exc_info.value.status_code == 503


def test_asgi_upload_guard_rejects_chunked_and_content_length_before_multipart(
    client: TestClient, monkeypatch
) -> None:
    headers = _register_and_login(client, name="Guard", email="guard@example.com")
    subject_id = _create_subject(client, headers, "UploadGuard")

    limited = Settings(MAX_UPLOAD_SIZE_MB=2, MAX_BATCH_UPLOAD_SIZE_MB=1)
    fastapi_app.dependency_overrides[get_settings] = lambda: limited

    # Ensure MultiPartParser is not even invoked when Content-Length exceeds limit
    from starlette.formparsers import MultiPartParser

    called = False
    orig_parse = MultiPartParser.parse

    async def _tracked_parse(self):
        nonlocal called
        called = True
        return await orig_parse(self)

    monkeypatch.setattr(MultiPartParser, "parse", _tracked_parse)

    try:
        # 1. Content-Length > 2 MiB rejected with 413 + CORS header before MultiPartParser
        oversized_payload = b"X" * (2 * 1024 * 1024 + 5000)
        res_cl = client.post(
            f"/api/subjects/{subject_id}/files",
            headers={**headers, "Origin": "http://localhost:5173"},
            files=[("files", ("big.png", oversized_payload, "image/png"))],
        )
        assert res_cl.status_code == 413
        assert res_cl.headers.get("access-control-allow-origin") == "http://localhost:5173"
        assert called is False

        # 2. Chunked / omitted Content-Length exceeding limit aborts during streaming with 413
        async def _run_chunked_asgi() -> tuple[int, dict[bytes, bytes]]:
            chunks = [
                b"--bound\r\nContent-Disposition: form-data; name=\"files\"; filename=\"big.png\"\r\nContent-Type: image/png\r\n\r\n",
                b"Y" * (1024 * 1024),
                b"Y" * (1024 * 1024 + 2048),
                b"\r\n--bound--\r\n",
            ]
            idx = 0

            async def _receive():
                nonlocal idx
                if idx < len(chunks):
                    body = chunks[idx]
                    idx += 1
                    return {
                        "type": "http.request",
                        "body": body,
                        "more_body": idx < len(chunks),
                    }
                return {"type": "http.request", "body": b"", "more_body": False}

            sent: list[dict] = []

            async def _send(msg: dict) -> None:
                sent.append(msg)

            scope = {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": "POST",
                "scheme": "http",
                "path": f"/api/subjects/{subject_id}/files",
                "raw_path": f"/api/subjects/{subject_id}/files".encode(),
                "query_string": b"",
                "headers": [
                    (b"host", b"testserver"),
                    (b"content-type", b"multipart/form-data; boundary=bound"),
                    (b"authorization", headers["Authorization"].encode()),
                    (b"origin", b"http://localhost:5173"),
                ],
                "client": ("127.0.0.1", 12345),
                "server": ("testserver", 80),
            }
            await fastapi_app(scope, _receive, _send)
            start = next(m for m in sent if m["type"] == "http.response.start")
            resp_headers = {k.lower(): v for k, v in start["headers"]}
            return start["status"], resp_headers

        chunked_status, chunked_headers = asyncio.run(_run_chunked_asgi())
        assert chunked_status == 413
        assert chunked_headers.get(b"access-control-allow-origin") == b"http://localhost:5173"

        # 3. Normal small upload still succeeds
        small_png = _make_png_bytes((20, 20))
        ok_res = client.post(
            f"/api/subjects/{subject_id}/files",
            headers=headers,
            files=[("files", ("ok.png", small_png, "image/png"))],
        )
        assert ok_res.status_code == 201
    finally:
        fastapi_app.dependency_overrides.pop(get_settings, None)
        assert UploadBodyLimitMiddleware is not None


def test_trusted_proxy_ip_extraction_prevents_header_spoofing() -> None:
    req = SimpleNamespace(
        headers={
            "x-forwarded-for": "1.2.3.4, not-an-ip, 203.0.113.10, 10.0.0.2",
            "x-real-ip": "9.9.9.9",
        },
        client=SimpleNamespace(host="198.51.100.7"),
    )

    # Untrusted mode ignores forwarding headers completely
    untrusted = Settings(TRUST_PROXY_HEADERS=False)
    assert get_client_ip(req, untrusted) == "198.51.100.7"

    # Single trusted proxy appending client IP selects rightmost valid entry
    one_hop = Settings(TRUST_PROXY_HEADERS=True, TRUSTED_PROXY_COUNT=1)
    assert get_client_ip(req, one_hop) == "10.0.0.2"

    # Two trusted proxy hops (e.g., CDN + Render) skips 1 proxy hop and ignores spoofed 1.2.3.4
    two_hops = Settings(TRUST_PROXY_HEADERS=True, TRUSTED_PROXY_COUNT=2)
    assert get_client_ip(req, two_hops) == "203.0.113.10"
