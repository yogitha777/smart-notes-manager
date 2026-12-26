from datetime import datetime, timedelta, timezone
import io
import uuid

from fastapi.testclient import TestClient
from PIL import Image
import pymupdf
from pypdf import PdfReader
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.main import app as fastapi_app
from app.models import GeneratedPDF, UploadedFile
from app.services.storage_service import (
    BaseStorageService,
    LocalPrivateStorageService,
    StorageError,
    StoragePayloadTooLargeError,
    SupabaseStorageService,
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


def _make_image_bytes(
    fmt: str, size: tuple[int, int], color: str = "navy", mode: str = "RGB"
) -> bytes:
    buf = io.BytesIO()
    img = Image.new(mode, size, color=color)
    img.save(buf, format=fmt)
    return buf.getvalue()


def _make_pdf_bytes(pages: list[tuple[str, tuple[float, float]]]) -> bytes:
    doc = pymupdf.open()
    for text, (w, h) in pages:
        page = doc.new_page(width=w, height=h)
        page.insert_text((48, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def test_image_to_pdf_portrait_landscape_and_existing_pdf_merge(
    client: TestClient,
    db_session: Session,
) -> None:
    headers = _register_and_login(client, name="Aarav", email="pdf1@example.com")
    subject_id = _create_subject(client, headers, "Artificial Intelligence")

    portrait_png = _make_image_bytes("PNG", (300, 600), color=(20, 40, 200, 128), mode="RGBA")
    landscape_jpg = _make_image_bytes("JPEG", (800, 400), color="darkgreen")
    existing_pdf = _make_pdf_bytes(
        [("Existing Page 1", (595, 842)), ("Existing Page 2", (842, 595))]
    )

    up = client.post(
        f"/api/subjects/{subject_id}/files",
        headers=headers,
        files=[
            ("files", ("portrait_note.png", portrait_png, "image/png")),
            ("files", ("landscape_board.jpg", landscape_jpg, "image/jpeg")),
            ("files", ("slides.pdf", existing_pdf, "application/pdf")),
        ],
    )
    assert up.status_code == 201

    gen = client.post(f"/api/subjects/{subject_id}/pdf/generate", headers=headers)
    assert gen.status_code == 200
    body = gen.json()
    assert body["filename"] == "Artificial_Intelligence_Notes.pdf"
    assert body["page_count"] == 4
    assert body["source_file_count"] == 3
    assert body["skipped_duplicates"] == 0
    assert body["status"] == "ready"
    assert body["last_generated_at"] is not None

    pdf_id = body["id"]

    # Stream inline & attachment download
    preview = client.get(f"/api/pdfs/{pdf_id}/content", headers=headers)
    assert preview.status_code == 200
    assert preview.headers["content-type"] == "application/pdf"
    assert "inline" in preview.headers["content-disposition"]
    assert "no-store" in preview.headers["cache-control"]

    download = client.get(f"/api/pdfs/{pdf_id}/content?download=true", headers=headers)
    assert download.status_code == 200
    assert "attachment" in download.headers["content-disposition"]

    # Inspect actual generated PDF page dimensions and text
    reader = PdfReader(io.BytesIO(preview.content))
    assert len(reader.pages) == 4
    # Page 0: portrait PNG -> height > width
    assert float(reader.pages[0].mediabox.height) > float(reader.pages[0].mediabox.width)
    # Page 1: landscape JPG -> width > height
    assert float(reader.pages[1].mediabox.width) > float(reader.pages[1].mediabox.height)
    # Page 2 & 3: existing PDF pages preserved with original orientations and text
    assert float(reader.pages[2].mediabox.height) > float(reader.pages[2].mediabox.width)
    assert float(reader.pages[3].mediabox.width) > float(reader.pages[3].mediabox.height)
    assert "Existing Page 1" in (reader.pages[2].extract_text() or "")
    assert "Existing Page 2" in (reader.pages[3].extract_text() or "")

    # Original uploads preserved untouched
    db_files = db_session.scalars(
        select(UploadedFile).where(UploadedFile.subject_id == uuid.UUID(subject_id))
    ).all()
    assert len(db_files) == 3


def test_duplicate_exclusion_deterministic_order_and_idempotent_regeneration(
    client: TestClient,
    db_session: Session,
    storage_service: LocalPrivateStorageService,
) -> None:
    headers = _register_and_login(client, name="Meera", email="pdforder@example.com")
    subject_id = _create_subject(client, headers, "DBMS")

    pdf_day1 = _make_pdf_bytes([("Day 1 Notes", (595, 842))])
    pdf_day2 = _make_pdf_bytes([("Day 2 Notes", (595, 842))])

    up1 = client.post(
        f"/api/subjects/{subject_id}/files",
        headers=headers,
        files=[
            ("files", ("day1.pdf", pdf_day1, "application/pdf")),
            ("files", ("day1_dup.pdf", pdf_day1, "application/pdf")),
        ],
    )
    assert up1.status_code == 201
    assert up1.json()["duplicate_count"] == 1

    # Adjust timestamp of first batch earlier so Day 1 < Day 2 deterministically
    f_rows = list(
        db_session.scalars(
            select(UploadedFile)
            .where(UploadedFile.subject_id == uuid.UUID(subject_id))
            .order_by(UploadedFile.sort_order.asc())
        ).all()
    )
    earlier = datetime.now(timezone.utc) - timedelta(days=1)
    for row in f_rows:
        row.uploaded_at = earlier
    db_session.commit()

    # Upload Day 2 note
    up2 = client.post(
        f"/api/subjects/{subject_id}/files",
        headers=headers,
        files=[("files", ("day2.pdf", pdf_day2, "application/pdf"))],
    )
    assert up2.status_code == 201
    day2_file_id = up2.json()["results"][0]["file"]["id"]

    # Generate first time: 3 files uploaded, 1 duplicate skipped -> 2 pages
    gen1 = client.post(f"/api/subjects/{subject_id}/pdf/generate", headers=headers)
    assert gen1.status_code == 200
    assert gen1.json()["page_count"] == 2
    assert gen1.json()["source_file_count"] == 2
    assert gen1.json()["skipped_duplicates"] == 1
    pdf_id = gen1.json()["id"]

    content1 = client.get(f"/api/pdfs/{pdf_id}/content", headers=headers).content
    reader1 = PdfReader(io.BytesIO(content1))
    assert "Day 1 Notes" in (reader1.pages[0].extract_text() or "")
    assert "Day 2 Notes" in (reader1.pages[1].extract_text() or "")

    # Repeated regeneration must NOT accumulate duplicate pages
    gen2 = client.post(f"/api/subjects/{subject_id}/pdf/generate", headers=headers)
    assert gen2.status_code == 200
    assert gen2.json()["id"] == pdf_id
    assert gen2.json()["page_count"] == 2

    # Only 1 generated PDF file exists in storage for this subject (superseded file deleted)
    gen_dir = storage_service.root_dir / str(f_rows[0].user_id) / "generated_pdfs" / subject_id
    stored_pdfs = list(gen_dir.glob("*.pdf"))
    assert len(stored_pdfs) == 1

    # Add a new note and regenerate -> 3 pages
    pdf_day3 = _make_pdf_bytes([("Day 3 Notes", (595, 842))])
    client.post(
        f"/api/subjects/{subject_id}/files",
        headers=headers,
        files=[("files", ("day3.pdf", pdf_day3, "application/pdf"))],
    )
    gen3 = client.post(f"/api/subjects/{subject_id}/pdf/generate", headers=headers)
    assert gen3.status_code == 200
    assert gen3.json()["page_count"] == 3

    # Delete Day 2 note and regenerate -> 2 pages (Day 1, Day 3)
    assert client.delete(f"/api/files/{day2_file_id}", headers=headers).status_code == 200
    gen4 = client.post(f"/api/subjects/{subject_id}/pdf/generate", headers=headers)
    assert gen4.status_code == 200
    assert gen4.json()["page_count"] == 2
    content4 = client.get(f"/api/pdfs/{pdf_id}/content", headers=headers).content
    reader4 = PdfReader(io.BytesIO(content4))
    assert "Day 1 Notes" in (reader4.pages[0].extract_text() or "")
    assert "Day 3 Notes" in (reader4.pages[1].extract_text() or "")


def test_empty_subject_returns_400_and_creates_no_pdf(
    client: TestClient,
    db_session: Session,
) -> None:
    headers = _register_and_login(client, name="Empty", email="empty_pdf@example.com")
    subject_id = _create_subject(client, headers, "Mathematics")

    res = client.post(f"/api/subjects/{subject_id}/pdf/generate", headers=headers)
    assert res.status_code == 400
    assert "no eligible notes" in res.json()["detail"].lower()
    assert (
        db_session.scalar(
            select(GeneratedPDF).where(GeneratedPDF.subject_id == uuid.UUID(subject_id))
        )
        is None
    )


def test_failed_regeneration_preserves_previous_valid_pdf_and_cleans_up(
    client: TestClient,
    db_session: Session,
    storage_service: LocalPrivateStorageService,
    monkeypatch,
) -> None:
    headers = _register_and_login(client, name="Safe", email="safe_pdf@example.com")
    subject_id = _create_subject(client, headers, "DSA")

    pdf1 = _make_pdf_bytes([("Valid v1", (595, 842))])
    client.post(
        f"/api/subjects/{subject_id}/files",
        headers=headers,
        files=[("files", ("v1.pdf", pdf1, "application/pdf"))],
    )
    gen_ok = client.post(f"/api/subjects/{subject_id}/pdf/generate", headers=headers)
    assert gen_ok.status_code == 200
    pdf_id = gen_ok.json()["id"]
    prev_row = db_session.get(GeneratedPDF, uuid.UUID(pdf_id))
    assert prev_row is not None
    prev_storage_path = prev_row.storage_path
    prev_bytes = storage_service.download_bytes(prev_storage_path)

    # 1. Storage upload failure during regeneration preserves previous valid PDF
    class FailingUploadStorage(BaseStorageService):
        def __init__(self, inner: LocalPrivateStorageService) -> None:
            self.inner = inner

        def upload_bytes(self, storage_path: str, content: bytes, content_type: str) -> None:
            raise StorageError("Simulated upload outage")

        def download_bytes(self, storage_path: str) -> bytes:
            return self.inner.download_bytes(storage_path)

        def delete_objects(self, storage_paths: list[str]) -> None:
            self.inner.delete_objects(storage_paths)

    fastapi_app.dependency_overrides[get_storage_service] = lambda: FailingUploadStorage(
        storage_service
    )
    try:
        fail_storage = client.post(
            f"/api/subjects/{subject_id}/pdf/generate", headers=headers
        )
        assert fail_storage.status_code == 502
    finally:
        fastapi_app.dependency_overrides[get_storage_service] = lambda: storage_service

    # Previous PDF still readable & unchanged
    after_storage_fail = client.get(f"/api/pdfs/{pdf_id}/content", headers=headers)
    assert after_storage_fail.status_code == 200
    assert after_storage_fail.content == prev_bytes

    # 2. DB commit failure during regeneration rolls back & cleans up new storage object
    original_commit = db_session.commit

    def _fail_commit() -> None:
        raise RuntimeError("Simulated DB failure")

    monkeypatch.setattr(db_session, "commit", _fail_commit)
    try:
        fail_db = client.post(
            f"/api/subjects/{subject_id}/pdf/generate", headers=headers
        )
        assert fail_db.status_code == 500
    finally:
        monkeypatch.setattr(db_session, "commit", original_commit)

    db_session.expire_all()
    restored = db_session.get(GeneratedPDF, uuid.UUID(pdf_id))
    assert restored is not None
    assert restored.storage_path == prev_storage_path
    assert restored.page_count == 1
    assert client.get(f"/api/pdfs/{pdf_id}/content", headers=headers).content == prev_bytes

    # Ensure compensating cleanup deleted the failed replacement PDF from storage
    gen_dir = storage_service.root_dir / str(restored.user_id) / "generated_pdfs" / subject_id
    assert [p.name for p in gen_dir.glob("*.pdf")] == [prev_storage_path.split("/")[-1]]


def test_pdf_unauthorized_and_cross_user_isolation(client: TestClient) -> None:
    headers_a = _register_and_login(client, name="Alice", email="pdfa@example.com")
    headers_b = _register_and_login(client, name="Bob", email="pdfb@example.com")

    subject_id = _create_subject(client, headers_a, "Compilers")
    client.post(
        f"/api/subjects/{subject_id}/files",
        headers=headers_a,
        files=[("files", ("ch1.pdf", _make_pdf_bytes([("Ch 1", (595, 842))]), "application/pdf"))],
    )
    gen = client.post(f"/api/subjects/{subject_id}/pdf/generate", headers=headers_a)
    assert gen.status_code == 200
    pdf_id = gen.json()["id"]

    # Unauthenticated blocked
    assert client.get("/api/pdfs").status_code == 401
    assert client.post(f"/api/subjects/{subject_id}/pdf/generate").status_code == 401
    assert client.get(f"/api/pdfs/{pdf_id}/content").status_code == 401

    # Bob cannot see Alice's PDF in /api/pdfs, generate on her subject, or download/preview it
    assert client.get("/api/pdfs", headers=headers_b).json() == []
    assert (
        client.post(
            f"/api/subjects/{subject_id}/pdf/generate", headers=headers_b
        ).status_code
        == 403
    )
    assert client.get(f"/api/pdfs/{pdf_id}/content", headers=headers_b).status_code == 403


def test_image_optimization_downscales_preserves_png_transparency_and_originals(
    client: TestClient,
    db_session: Session,
    storage_service: LocalPrivateStorageService,
) -> None:
    headers = _register_and_login(client, name="Maya", email="pdfopt@example.com")
    subject_id = _create_subject(client, headers, "Computer Graphics")

    portrait_jpg = _make_image_bytes("JPEG", (3000, 4000), color="darkblue")
    landscape_png = _make_image_bytes(
        "PNG", (2800, 2100), color=(20, 140, 220, 128), mode="RGBA"
    )
    small_diagram_png = _make_image_bytes("PNG", (400, 300), color="white", mode="RGB")

    up = client.post(
        f"/api/subjects/{subject_id}/files",
        headers=headers,
        files=[
            ("files", ("01_portrait_scan.jpg", portrait_jpg, "image/jpeg")),
            ("files", ("02_diagram_alpha.png", landscape_png, "image/png")),
            ("files", ("03_small_diagram.png", small_diagram_png, "image/png")),
        ],
    )
    assert up.status_code == 201
    uploaded_rows = list(
        db_session.scalars(
            select(UploadedFile)
            .where(UploadedFile.subject_id == uuid.UUID(subject_id))
            .order_by(UploadedFile.original_filename.asc())
        ).all()
    )
    assert len(uploaded_rows) == 3

    optimized_settings = Settings(
        _env_file=None,
        PDF_IMAGE_MAX_DIMENSION=1200,
        PDF_IMAGE_JPEG_QUALITY=80,
    )
    fastapi_app.dependency_overrides[get_settings] = lambda: optimized_settings
    try:
        gen = client.post(f"/api/subjects/{subject_id}/pdf/generate", headers=headers)
    finally:
        fastapi_app.dependency_overrides.pop(get_settings, None)

    assert gen.status_code == 200
    body = gen.json()
    assert body["page_count"] == 3
    pdf_id = body["id"]

    content_res = client.get(f"/api/pdfs/{pdf_id}/content", headers=headers)
    assert content_res.status_code == 200

    with pymupdf.open(stream=content_res.content, filetype="pdf") as doc:
        assert len(doc) == 3
        assert doc[0].rect.width < doc[0].rect.height
        assert doc[1].rect.width > doc[1].rect.height
        assert doc[2].rect.width > doc[2].rect.height

        jpg_images = doc[0].get_images(full=True)
        assert len(jpg_images) == 1
        jpg_xref, _, jpg_w, jpg_h, *_ = jpg_images[0]
        assert (jpg_w, jpg_h) == (900, 1200)
        assert doc.extract_image(jpg_xref)["ext"] == "jpeg"

        png_images = doc[1].get_images(full=True)
        assert len(png_images) == 1
        png_xref, png_smask, png_w, png_h, *_ = png_images[0]
        assert (png_w, png_h) == (1200, 900)
        assert png_smask > 0
        assert doc.extract_image(png_xref)["ext"] == "png"

        small_images = doc[2].get_images(full=True)
        assert len(small_images) == 1
        small_xref, _, small_w, small_h, *_ = small_images[0]
        assert (small_w, small_h) == (400, 300)
        assert doc.extract_image(small_xref)["ext"] == "png"

    # Original uploaded bytes and sizes in private storage remain untouched
    assert storage_service.download_bytes(uploaded_rows[0].storage_path) == portrait_jpg
    assert storage_service.download_bytes(uploaded_rows[1].storage_path) == landscape_png
    assert storage_service.download_bytes(uploaded_rows[2].storage_path) == small_diagram_png
    assert uploaded_rows[0].file_size_bytes == len(portrait_jpg)
    assert uploaded_rows[1].file_size_bytes == len(landscape_png)
    assert uploaded_rows[2].file_size_bytes == len(small_diagram_png)


def test_storage_413_payload_too_large_preserves_existing_pdf(
    client: TestClient,
    db_session: Session,
    storage_service: LocalPrivateStorageService,
) -> None:
    # 1. SupabaseStorageService maps upstream 413 error to StoragePayloadTooLargeError
    class _FakeBucketClient:
        def upload(self, path: str, file: bytes, file_options: dict) -> None:
            raise RuntimeError(
                "{'statusCode': 413, 'error': 'Payload too large', "
                "'message': 'The object exceeded the maximum allowed size.'}"
            )

    class _FakeStorageRoot:
        def from_(self, bucket: str) -> _FakeBucketClient:
            return _FakeBucketClient()

    class _FakeSupabaseClient:
        storage = _FakeStorageRoot()

    fake_supabase_storage = SupabaseStorageService.__new__(SupabaseStorageService)
    fake_supabase_storage.bucket = "notes-private"
    fake_supabase_storage._client = _FakeSupabaseClient()

    with pytest.raises(StoragePayloadTooLargeError):
        fake_supabase_storage.upload_bytes("u/generated_pdfs/s/doc.pdf", b"%PDF", "application/pdf")

    # 2. HTTP endpoint returns 413 and preserves existing generated PDF + DB record
    headers = _register_and_login(client, name="Rohan", email="pdf413@example.com")
    subject_id = _create_subject(client, headers, "Distributed Systems")
    pdf1 = _make_pdf_bytes([("Initial Notes", (595, 842))])

    up1 = client.post(
        f"/api/subjects/{subject_id}/files",
        headers=headers,
        files=[("files", ("v1.pdf", pdf1, "application/pdf"))],
    )
    assert up1.status_code == 201

    gen_ok = client.post(f"/api/subjects/{subject_id}/pdf/generate", headers=headers)
    assert gen_ok.status_code == 200
    pdf_id = gen_ok.json()["id"]
    prev_row = db_session.get(GeneratedPDF, uuid.UUID(pdf_id))
    assert prev_row is not None
    prev_storage_path = prev_row.storage_path
    prev_bytes = storage_service.download_bytes(prev_storage_path)

    class PayloadTooLargeStorage(BaseStorageService):
        def __init__(self, inner: LocalPrivateStorageService) -> None:
            self.inner = inner

        def upload_bytes(self, storage_path: str, content: bytes, content_type: str) -> None:
            raise StoragePayloadTooLargeError("Storage object exceeded maximum allowed size")

        def download_bytes(self, storage_path: str) -> bytes:
            return self.inner.download_bytes(storage_path)

        def delete_objects(self, storage_paths: list[str]) -> None:
            self.inner.delete_objects(storage_paths)

    fastapi_app.dependency_overrides[get_storage_service] = lambda: PayloadTooLargeStorage(
        storage_service
    )
    try:
        fail_413 = client.post(f"/api/subjects/{subject_id}/pdf/generate", headers=headers)
        assert fail_413.status_code == 413
        assert "previous pdf was preserved" in fail_413.json()["detail"].lower()
    finally:
        fastapi_app.dependency_overrides[get_storage_service] = lambda: storage_service

    db_session.expire_all()
    restored = db_session.get(GeneratedPDF, uuid.UUID(pdf_id))
    assert restored is not None
    assert restored.storage_path == prev_storage_path
    assert restored.page_count == 1
    after_fail = client.get(f"/api/pdfs/{pdf_id}/content", headers=headers)
    assert after_fail.status_code == 200
    assert after_fail.content == prev_bytes
