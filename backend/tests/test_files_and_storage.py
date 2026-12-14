import io
import uuid

from fastapi.testclient import TestClient
from PIL import Image
import pymupdf
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.main import app as fastapi_app
from app.models import GeneratedPDF, Subject, UploadedFile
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


def _create_subject(client: TestClient, headers: dict[str, str], name: str) -> str:
    res = client.post("/api/subjects", headers=headers, json={"name": name})
    assert res.status_code == 201
    return res.json()["id"]


def _make_png_bytes(color: str = "blue") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), color=color).save(buf, format="PNG")
    return buf.getvalue()


def _make_jpeg_bytes(color: str = "red") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (50, 40), color=color).save(buf, format="JPEG")
    return buf.getvalue()


def _make_pdf_bytes(text: str = "Lecture 1") -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def test_upload_list_preview_download_and_preserve_originals(
    client: TestClient,
    db_session: Session,
    storage_service: LocalPrivateStorageService,
) -> None:
    headers = _register_and_login(client, name="Aarav", email="upload1@example.com")
    subject_id = _create_subject(client, headers, "Artificial Intelligence")

    png_bytes = _make_png_bytes()
    jpg_bytes = _make_jpeg_bytes()
    pdf_bytes = _make_pdf_bytes("AI Notes")

    upload_res = client.post(
        f"/api/subjects/{subject_id}/files",
        headers=headers,
        files=[
            ("files", ("board_photo.png", png_bytes, "image/png")),
            ("files", ("diagram.jpg", jpg_bytes, "image/jpeg")),
            ("files", ("slides.pdf", pdf_bytes, "application/pdf")),
        ],
    )
    assert upload_res.status_code == 201
    body = upload_res.json()
    assert body["total_submitted"] == 3
    assert body["succeeded_count"] == 3
    assert body["failed_count"] == 0
    assert body["duplicate_count"] == 0

    # Unique UUID-based storage paths and exact byte preservation
    db_files = list(
        db_session.scalars(
            select(UploadedFile).where(UploadedFile.subject_id == uuid.UUID(subject_id))
        ).all()
    )
    assert len(db_files) == 3
    storage_paths = [f.storage_path for f in db_files]
    assert len(set(storage_paths)) == 3
    for record in db_files:
        assert "board_photo" not in record.storage_path
        assert "slides" not in record.storage_path

    # Subject-wise and date-wise listing
    list_res = client.get(f"/api/subjects/{subject_id}/files", headers=headers)
    assert list_res.status_code == 200
    listed = list_res.json()
    assert listed["total_files"] == 3
    assert len(listed["groups"]) == 1

    # Preview & download return original unaltered bytes with private cache headers
    png_item = next(f for f in listed["files"] if f["original_filename"] == "board_photo.png")
    preview_res = client.get(f"/api/files/{png_item['id']}/content", headers=headers)
    assert preview_res.status_code == 200
    assert preview_res.content == png_bytes
    assert "inline" in preview_res.headers["content-disposition"]
    assert preview_res.headers["x-content-type-options"] == "nosniff"
    assert "no-store" in preview_res.headers["cache-control"]

    download_res = client.get(
        f"/api/files/{png_item['id']}/content?download=true", headers=headers
    )
    assert download_res.status_code == 200
    assert download_res.content == png_bytes
    assert "attachment" in download_res.headers["content-disposition"]

    # Uploading must NOT auto-create or auto-generate a consolidated PDF
    assert (
        db_session.scalar(
            select(GeneratedPDF).where(GeneratedPDF.subject_id == uuid.UUID(subject_id))
        )
        is None
    )


def test_validation_partial_batch_failure_and_duplicate_warning(
    client: TestClient,
    db_session: Session,
) -> None:
    headers = _register_and_login(client, name="Meera", email="batch@example.com")
    subject_id = _create_subject(client, headers, "DBMS")

    png_bytes = _make_png_bytes()

    # Partial batch: 1 valid PNG, 1 invalid spoofed JPG, 1 unsupported .txt
    partial = client.post(
        f"/api/subjects/{subject_id}/files",
        headers=headers,
        files=[
            ("files", ("valid.png", png_bytes, "image/png")),
            ("files", ("fake.jpg", b"not-a-jpeg-file", "image/jpeg")),
            ("files", ("notes.txt", b"plain text", "text/plain")),
        ],
    )
    assert partial.status_code == 207
    p_data = partial.json()
    assert p_data["succeeded_count"] == 1
    assert p_data["failed_count"] == 2
    assert p_data["results"][0]["status"] == "uploaded"
    assert p_data["results"][1]["status"] == "failed"
    assert p_data["results"][2]["status"] == "failed"

    # Duplicate upload allowed with non-blocking warning and distinct storage path
    dup_res = client.post(
        f"/api/subjects/{subject_id}/files",
        headers=headers,
        files=[("files", ("valid_copy.png", png_bytes, "image/png"))],
    )
    assert dup_res.status_code == 201
    d_data = dup_res.json()
    assert d_data["duplicate_count"] == 1
    assert d_data["results"][0]["duplicate_warning"] is True
    assert d_data["results"][0]["warning"] is not None

    # All-failed batch returns 400 with per-file breakdown
    all_bad = client.post(
        f"/api/subjects/{subject_id}/files",
        headers=headers,
        files=[
            ("files", ("empty.png", b"", "image/png")),
            ("files", ("corrupt.pdf", b"%PDF-1.4\nbroken", "application/pdf")),
        ],
    )
    assert all_bad.status_code == 400
    assert all_bad.json()["failed_count"] == 2

    # Size limit validation
    tiny_settings = Settings(MAX_UPLOAD_SIZE_MB=0)
    fastapi_app.dependency_overrides[get_settings] = lambda: tiny_settings
    try:
        too_big = client.post(
            f"/api/subjects/{subject_id}/files",
            headers=headers,
            files=[("files", ("valid.png", png_bytes, "image/png"))],
        )
        assert too_big.status_code == 400
        assert "exceeds" in too_big.json()["results"][0]["error"].lower()
    finally:
        fastapi_app.dependency_overrides.pop(get_settings, None)


def test_upload_compensating_cleanup_on_db_failure_and_storage_failure(
    client: TestClient,
    db_session: Session,
    storage_service: LocalPrivateStorageService,
    monkeypatch,
) -> None:
    headers = _register_and_login(client, name="Dev", email="rollback@example.com")
    subject_id = _create_subject(client, headers, "OS")
    png_bytes = _make_png_bytes()

    # 1. Simulate DB failure after storage upload -> compensating cleanup deletes stored object
    original_commit = db_session.commit

    def _failing_commit() -> None:
        raise RuntimeError("Simulated DB commit failure")

    monkeypatch.setattr(db_session, "commit", _failing_commit)
    try:
        res = client.post(
            f"/api/subjects/{subject_id}/files",
            headers=headers,
            files=[("files", ("lecture.png", png_bytes, "image/png"))],
        )
    finally:
        monkeypatch.setattr(db_session, "commit", original_commit)

    assert res.status_code == 400
    assert res.json()["failed_count"] == 1
    assert (
        db_session.scalars(
            select(UploadedFile).where(UploadedFile.subject_id == uuid.UUID(subject_id))
        ).all()
        == []
    )
    # No orphaned files left on disk in private storage
    stored_files = [p for p in storage_service.root_dir.rglob("*") if p.is_file()]
    assert stored_files == []

    # 2. Simulate storage upload failure on second file in batch
    class FailingSecondUploadStorage(BaseStorageService):
        def __init__(self, inner: LocalPrivateStorageService) -> None:
            self.inner = inner
            self.calls = 0

        def upload_bytes(self, storage_path: str, content: bytes, content_type: str) -> None:
            self.calls += 1
            if self.calls == 2:
                raise StorageError("Simulated Supabase storage outage")
            self.inner.upload_bytes(storage_path, content, content_type)

        def download_bytes(self, storage_path: str) -> bytes:
            return self.inner.download_bytes(storage_path)

        def delete_objects(self, storage_paths: list[str]) -> None:
            self.inner.delete_objects(storage_paths)

    faulty_storage = FailingSecondUploadStorage(storage_service)
    fastapi_app.dependency_overrides[get_storage_service] = lambda: faulty_storage
    try:
        res2 = client.post(
            f"/api/subjects/{subject_id}/files",
            headers=headers,
            files=[
                ("files", ("first.png", png_bytes, "image/png")),
                ("files", ("second.png", _make_png_bytes("green"), "image/png")),
            ],
        )
    finally:
        fastapi_app.dependency_overrides[get_storage_service] = lambda: storage_service

    assert res2.status_code == 207
    assert res2.json()["succeeded_count"] == 1
    assert res2.json()["failed_count"] == 1
    rows = db_session.scalars(
        select(UploadedFile).where(UploadedFile.subject_id == uuid.UUID(subject_id))
    ).all()
    assert len(rows) == 1
    assert rows[0].original_filename == "first.png"


def test_file_and_subject_delete_abort_when_storage_delete_fails(
    client: TestClient,
    db_session: Session,
    storage_service: LocalPrivateStorageService,
) -> None:
    headers = _register_and_login(client, name="Riya", email="delguard@example.com")
    subject_id = _create_subject(client, headers, "Networks")

    upload = client.post(
        f"/api/subjects/{subject_id}/files",
        headers=headers,
        files=[("files", ("net.png", _make_png_bytes(), "image/png"))],
    )
    assert upload.status_code == 201
    file_id = upload.json()["results"][0]["file"]["id"]

    class FailingDeleteStorage(BaseStorageService):
        def __init__(self, inner: LocalPrivateStorageService) -> None:
            self.inner = inner

        def upload_bytes(self, storage_path: str, content: bytes, content_type: str) -> None:
            self.inner.upload_bytes(storage_path, content, content_type)

        def download_bytes(self, storage_path: str) -> bytes:
            return self.inner.download_bytes(storage_path)

        def delete_objects(self, storage_paths: list[str]) -> None:
            raise StorageError("Simulated delete failure")

    fastapi_app.dependency_overrides[get_storage_service] = lambda: FailingDeleteStorage(
        storage_service
    )
    try:
        # Single file delete fails 502 and preserves DB row
        file_del = client.delete(f"/api/files/{file_id}", headers=headers)
        assert file_del.status_code == 502
        assert db_session.get(UploadedFile, uuid.UUID(file_id)) is not None

        # Subject delete fails 502 and preserves Subject + UploadedFile DB rows
        subj_del = client.delete(f"/api/subjects/{subject_id}", headers=headers)
        assert subj_del.status_code == 502
        assert db_session.get(Subject, uuid.UUID(subject_id)) is not None
        assert db_session.get(UploadedFile, uuid.UUID(file_id)) is not None
    finally:
        fastapi_app.dependency_overrides[get_storage_service] = lambda: storage_service

    # Once storage recovers, subject delete cleans storage objects AND cascades DB rows
    subj_del_ok = client.delete(f"/api/subjects/{subject_id}", headers=headers)
    assert subj_del_ok.status_code == 200
    assert db_session.get(Subject, uuid.UUID(subject_id)) is None
    assert db_session.get(UploadedFile, uuid.UUID(file_id)) is None
    remaining_files = [p for p in storage_service.root_dir.rglob("*") if p.is_file()]
    assert remaining_files == []


def test_single_file_delete_and_cross_user_isolation(
    client: TestClient,
    storage_service: LocalPrivateStorageService,
) -> None:
    headers_a = _register_and_login(client, name="Alice", email="filea@example.com")
    headers_b = _register_and_login(client, name="Bob", email="fileb@example.com")

    subject_id = _create_subject(client, headers_a, "Algorithms")
    up = client.post(
        f"/api/subjects/{subject_id}/files",
        headers=headers_a,
        files=[("files", ("algo.pdf", _make_pdf_bytes("Sorting"), "application/pdf"))],
    )
    assert up.status_code == 201
    file_id = up.json()["results"][0]["file"]["id"]

    # Unauthenticated blocked
    assert client.get(f"/api/subjects/{subject_id}/files").status_code == 401
    assert client.get(f"/api/files/{file_id}/content").status_code == 401
    assert client.delete(f"/api/files/{file_id}").status_code == 401

    # Bob cannot list, upload to, preview, or delete Alice's files
    assert client.get(f"/api/subjects/{subject_id}/files", headers=headers_b).status_code == 403
    assert (
        client.post(
            f"/api/subjects/{subject_id}/files",
            headers=headers_b,
            files=[("files", ("hack.png", _make_png_bytes(), "image/png"))],
        ).status_code
        == 403
    )
    assert client.get(f"/api/files/{file_id}/content", headers=headers_b).status_code == 403
    assert client.delete(f"/api/files/{file_id}", headers=headers_b).status_code == 403

    # Owner deletes file cleanly
    del_res = client.delete(f"/api/files/{file_id}", headers=headers_a)
    assert del_res.status_code == 200
    assert [p for p in storage_service.root_dir.rglob("*") if p.is_file()] == []
