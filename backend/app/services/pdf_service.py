from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import io
import logging
from pathlib import Path
import re
import tempfile
import threading
import uuid

from fastapi import HTTPException, status
from PIL import Image, ImageOps, UnidentifiedImageError
import pymupdf
from pypdf import PdfReader
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.dependencies import get_owned_subject, get_readable_pdf
from app.models.generated_pdf import GeneratedPDF
from app.models.subject import Subject
from app.models.uploaded_file import UploadedFile
from app.models.user import User
from app.schemas.pdf import GeneratedPDFResponse
from app.services.storage_service import (
    BaseStorageService,
    StorageError,
    StorageObjectNotFoundError,
    StoragePayloadTooLargeError,
)

logger = logging.getLogger(__name__)

# Standard A4 dimensions in PDF points (1 inch = 72 pt)
_A4_PORTRAIT_W = 595.0
_A4_PORTRAIT_H = 842.0
_PAGE_MARGIN_PT = 24.0
_ELIGIBLE_TYPES = ("jpg", "jpeg", "png", "pdf")

# Process-local lock registry used ONLY for non-PostgreSQL dialects (such as local
# SQLite tests and single-process development). Production multi-worker deployments
# enforce cross-worker serialization via PostgreSQL session-level advisory locks.
_LOCAL_PDF_LOCKS_GUARD = threading.Lock()
_LOCAL_PDF_LOCKS: dict[uuid.UUID, threading.Lock] = {}


class PDFBuildError(Exception):
    """Raised when source files cannot be converted or merged into a PDF."""


def _subject_pdf_lock_key(subject_id: uuid.UUID) -> int:
    """Derive a deterministic signed 64-bit advisory lock key for a subject."""
    digest = hashlib.sha256(f"pdf_generate:{subject_id}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=True)


def _get_local_pdf_lock(subject_id: uuid.UUID) -> threading.Lock:
    with _LOCAL_PDF_LOCKS_GUARD:
        lock = _LOCAL_PDF_LOCKS.get(subject_id)
        if lock is None:
            lock = threading.Lock()
            _LOCAL_PDF_LOCKS[subject_id] = lock
        return lock


@contextmanager
def _acquire_pdf_generation_lock(db: Session, subject_id: uuid.UUID) -> Iterator[None]:
    """
    Acquire a non-blocking per-subject lock for PDF generation.

    On PostgreSQL, opens a dedicated connection from the engine and acquires a
    session-level advisory lock (`pg_try_advisory_lock`) so request Session
    commits/rollbacks and slow Storage HTTP calls never hold open DB transactions or
    row locks. Always unlocks and closes (or invalidates on unlock failure) before
    returning the connection to the pool.

    On non-PostgreSQL backends (SQLite dev/tests), falls back to a process-local
    non-blocking threading lock; this fallback is strictly single-process and must
    not be treated as multi-worker production locking.
    """
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        lock_key = _subject_pdf_lock_key(subject_id)
        lock_engine = getattr(bind, "engine", bind)
        conn = lock_engine.connect()
        acquired = False
        try:
            acquired = bool(
                conn.execute(
                    text("SELECT pg_try_advisory_lock(:key)"),
                    {"key": lock_key},
                ).scalar()
            )
            conn.commit()
            if not acquired:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="PDF generation is already in progress for this subject. Please wait a moment and try again.",
                )
            yield
        finally:
            if acquired:
                try:
                    if conn.in_transaction():
                        conn.rollback()
                    conn.execute(
                        text("SELECT pg_advisory_unlock(:key)"),
                        {"key": lock_key},
                    )
                    conn.commit()
                except Exception:  # noqa: BLE001
                    logger.exception(
                        "Failed to release PostgreSQL advisory lock for subject %s; invalidating connection.",
                        subject_id,
                    )
                    try:
                        conn.invalidate()
                    except Exception:  # noqa: BLE001
                        pass
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
        return

    local_lock = _get_local_pdf_lock(subject_id)
    if not local_lock.acquire(blocking=False):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="PDF generation is already in progress for this subject. Please wait a moment and try again.",
        )
    try:
        yield
    finally:
        local_lock.release()


def build_subject_pdf_filename(subject_name: str) -> str:
    """Create a predictable, filesystem-safe consolidated PDF filename for a subject."""
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", subject_name.strip()).strip("_")
    slug = re.sub(r"_+", "_", slug)
    if not slug:
        slug = "Subject"
    return f"{slug[:180]}_Notes.pdf"


def _prepare_image_file(
    raw_bytes: bytes,
    file_type: str,
    target_path: Path,
    max_image_pixels: int | None = None,
    max_dimension: int | None = None,
    jpeg_quality: int | None = None,
) -> tuple[int, int]:
    """
    Normalize EXIF orientation, proportionally downscale oversized images, and
    selectively encode for PDF embedding without modifying original uploads:
    - PNG inputs stay lossless PNG (preserving transparency and crisp text/diagrams).
    - JPEG inputs are encoded as RGB JPEG at configurable quality.
    Returns (width, height) in pixels.
    """
    defaults = get_settings()
    pixel_limit = (
        max_image_pixels if max_image_pixels is not None else defaults.MAX_IMAGE_PIXELS
    )
    dim_limit = (
        max_dimension if max_dimension is not None else defaults.PDF_IMAGE_MAX_DIMENSION
    )
    quality = (
        jpeg_quality if jpeg_quality is not None else defaults.PDF_IMAGE_JPEG_QUALITY
    )
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            raw_w, raw_h = img.size
            if raw_w <= 0 or raw_h <= 0:
                raise PDFBuildError("Image has invalid zero dimensions.")
            if raw_w * raw_h > pixel_limit:
                raise PDFBuildError(
                    f"Image exceeds safe pixel limit ({pixel_limit:,} pixels)."
                )
            img = ImageOps.exif_transpose(img)
            width, height = img.size
            if width <= 0 or height <= 0:
                raise PDFBuildError("Image has invalid zero dimensions.")

            longest_side = max(width, height)
            if longest_side > dim_limit:
                scale = dim_limit / float(longest_side)
                new_w = max(1, round(width * scale))
                new_h = max(1, round(height * scale))
                img = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
                width, height = img.size

            has_transparency = img.mode in ("RGBA", "LA", "PA") or (
                img.mode == "P" and "transparency" in img.info
            )

            if file_type == "png":
                if has_transparency:
                    out_img = img.convert("RGBA") if img.mode != "RGBA" else img
                elif img.mode not in ("RGB", "L"):
                    out_img = img.convert("RGB")
                else:
                    out_img = img
                out_img.save(target_path, format="PNG", optimize=True, compress_level=9)
            else:
                if has_transparency:
                    rgba = img.convert("RGBA")
                    background = Image.new("RGB", rgba.size, (255, 255, 255))
                    background.paste(rgba, mask=rgba.split()[-1])
                    out_img = background
                elif img.mode != "RGB":
                    out_img = img.convert("RGB")
                else:
                    out_img = img
                out_img.save(
                    target_path, format="JPEG", quality=quality, optimize=True
                )
            return width, height
    except PDFBuildError:
        raise
    except (Image.DecompressionBombError, UnidentifiedImageError, OSError, ValueError) as exc:
        raise PDFBuildError(f"Unable to process image: {exc}") from exc


def _append_source_to_pdf(
    *,
    out_doc: pymupdf.Document,
    file_row: UploadedFile,
    storage: BaseStorageService,
    tmp_dir: Path,
    file_index: int,
    current_pages: int,
    max_pages: int,
    max_image_pixels: int,
    max_image_dimension: int,
    jpeg_quality: int,
) -> int:
    """
    Download and append a single eligible source file into `out_doc`, returning the
    number of pages added while releasing source buffers immediately afterward.
    """
    try:
        raw_bytes = storage.download_bytes(file_row.storage_path)
    except StorageObjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Source file '{file_row.original_filename}' is missing from private storage.",
        ) from exc
    except StorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Unable to read '{file_row.original_filename}' from private storage.",
        ) from exc

    if file_row.file_type in ("jpg", "jpeg", "png"):
        if current_pages + 1 > max_pages:
            raise PDFBuildError(
                f"Consolidated PDF exceeds the maximum allowed {max_pages} pages."
            )
        ext = "png" if file_row.file_type == "png" else "jpg"
        img_tmp = tmp_dir / f"img_{file_index}.{ext}"
        try:
            img_w, img_h = _prepare_image_file(
                raw_bytes,
                file_row.file_type,
                img_tmp,
                max_image_pixels=max_image_pixels,
                max_dimension=max_image_dimension,
                jpeg_quality=jpeg_quality,
            )
            raw_bytes = b""

            # Choose landscape or portrait A4 based on image aspect ratio
            if img_w > img_h:
                page_w, page_h = _A4_PORTRAIT_H, _A4_PORTRAIT_W
            else:
                page_w, page_h = _A4_PORTRAIT_W, _A4_PORTRAIT_H

            page = out_doc.new_page(width=page_w, height=page_h)
            rect = pymupdf.Rect(
                _PAGE_MARGIN_PT,
                _PAGE_MARGIN_PT,
                page_w - _PAGE_MARGIN_PT,
                page_h - _PAGE_MARGIN_PT,
            )
            page.insert_image(
                rect,
                filename=str(img_tmp),
                keep_proportion=True,
            )
            return 1
        finally:
            img_tmp.unlink(missing_ok=True)

    if file_row.file_type == "pdf":
        src_doc = None
        try:
            src_doc = pymupdf.open(stream=raw_bytes, filetype="pdf")
            raw_bytes = b""
            if src_doc.needs_pass:
                raise PDFBuildError(
                    f"Encrypted PDF cannot be merged: {file_row.original_filename}"
                )
            added_pages = src_doc.page_count
            if added_pages < 1:
                raise PDFBuildError(
                    f"PDF contains no pages: {file_row.original_filename}"
                )
            if current_pages + added_pages > max_pages:
                raise PDFBuildError(
                    f"Consolidated PDF exceeds the maximum allowed {max_pages} pages."
                )
            out_doc.insert_pdf(src_doc)
            return added_pages
        except PDFBuildError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise PDFBuildError(
                f"Failed to read PDF '{file_row.original_filename}': {exc}"
            ) from exc
        finally:
            if src_doc is not None:
                src_doc.close()

    return 0


def _build_and_upload_consolidated_pdf(
    *,
    unique_files: list[UploadedFile],
    storage: BaseStorageService,
    storage_path: str,
    settings: Settings,
) -> tuple[int, int]:
    """
    Stream eligible source files one at a time into a temporary consolidated PDF,
    verify page count and output size bounds before buffering, and upload to storage.
    Returns (page_count, file_size_bytes).
    """
    max_pages = settings.MAX_GENERATED_PDF_PAGES
    max_pdf_bytes = settings.MAX_GENERATED_PDF_SIZE_MB * 1024 * 1024
    max_image_pixels = settings.MAX_IMAGE_PIXELS
    max_image_dimension = settings.PDF_IMAGE_MAX_DIMENSION
    jpeg_quality = settings.PDF_IMAGE_JPEG_QUALITY

    with tempfile.TemporaryDirectory(prefix="smart_notes_pdf_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        output_path = tmp_dir / "consolidated.pdf"
        out_doc = pymupdf.open()
        total_pages = 0
        try:
            for idx, file_row in enumerate(unique_files):
                total_pages += _append_source_to_pdf(
                    out_doc=out_doc,
                    file_row=file_row,
                    storage=storage,
                    tmp_dir=tmp_dir,
                    file_index=idx,
                    current_pages=total_pages,
                    max_pages=max_pages,
                    max_image_pixels=max_image_pixels,
                    max_image_dimension=max_image_dimension,
                    jpeg_quality=jpeg_quality,
                )

            if out_doc.page_count < 1:
                raise PDFBuildError("Consolidated PDF produced zero pages.")

            out_doc.save(
                str(output_path),
                garbage=4,
                deflate=True,
                deflate_images=True,
                deflate_fonts=True,
            )
        finally:
            out_doc.close()

        output_size = output_path.stat().st_size
        if output_size > max_pdf_bytes:
            raise PDFBuildError(
                f"Generated PDF exceeds the {settings.MAX_GENERATED_PDF_SIZE_MB} MB output size limit. "
                "Try removing or splitting oversized files before regenerating."
            )

        # Verify output PDF readability and exact page count from disk before reading bytes
        reader = PdfReader(str(output_path))
        page_count = len(reader.pages)
        if page_count < 1:
            raise PDFBuildError("Generated PDF verification failed (0 pages).")
        if page_count > max_pages:
            raise PDFBuildError(
                f"Consolidated PDF exceeds the maximum allowed {max_pages} pages."
            )

        pdf_bytes = output_path.read_bytes()
        try:
            storage.upload_bytes(storage_path, pdf_bytes, "application/pdf")
        except StoragePayloadTooLargeError as exc:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=(
                    "Generated PDF exceeds the private storage bucket size limit. "
                    "Please remove or split large files and try again. Any previous PDF was preserved."
                ),
            ) from exc
        except StorageError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Failed to store generated PDF in private storage. Any previous PDF was preserved.",
            ) from exc
        finally:
            pdf_bytes = b""

        return page_count, output_size


def _to_pdf_response(
    pdf: GeneratedPDF, subject_name: str, skipped_duplicates: int = 0
) -> GeneratedPDFResponse:
    return GeneratedPDFResponse(
        id=pdf.id,
        subject_id=pdf.subject_id,
        subject_name=subject_name,
        filename=pdf.filename,
        page_count=pdf.page_count,
        file_size_bytes=pdf.file_size_bytes,
        source_file_count=pdf.source_file_count,
        skipped_duplicates=skipped_duplicates,
        status=pdf.status,
        error_message=pdf.error_message,
        last_generated_at=pdf.last_generated_at,
        created_at=pdf.created_at,
        updated_at=pdf.updated_at,
    )


def generate_subject_pdf(
    db: Session,
    storage: BaseStorageService,
    user: User,
    subject_id: uuid.UUID,
    settings: Settings | None = None,
) -> GeneratedPDFResponse:
    """
    Manually build or rebuild the single consolidated PDF for an owned subject.

    Concurrency safety: serializes per-subject generation with a non-blocking lock
    (PostgreSQL session-level advisory lock on a dedicated connection in production;
    process-local threading lock for SQLite dev/tests).
    Memory safety: processes each source file one at a time without retaining all
    source payloads in memory simultaneously.
    Ordering rule: uploaded_at ASC, sort_order ASC, id ASC.
    Duplicate exclusion: keeps first occurrence per SHA-256 hash within the subject.
    Failure safety: never deletes the previous valid PDF until the replacement PDF
    has been generated, uploaded to storage, and committed to the database.
    """
    active_settings = settings or get_settings()
    subject = get_owned_subject(db, subject_id, user)

    with _acquire_pdf_generation_lock(db, subject.id):
        ordered_files = list(
            db.scalars(
                select(UploadedFile)
                .where(
                    UploadedFile.subject_id == subject.id,
                    UploadedFile.user_id == user.id,
                    UploadedFile.file_type.in_(_ELIGIBLE_TYPES),
                )
                .order_by(
                    UploadedFile.uploaded_at.asc(),
                    UploadedFile.sort_order.asc(),
                    UploadedFile.id.asc(),
                )
            ).all()
        )

        if not ordered_files:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No eligible notes found for this subject. Upload at least one JPG, JPEG, PNG, or PDF first.",
            )

        seen_hashes: set[str] = set()
        unique_files: list[UploadedFile] = []
        skipped_duplicates = 0
        for f in ordered_files:
            if f.sha256_hash in seen_hashes:
                skipped_duplicates += 1
                continue
            seen_hashes.add(f.sha256_hash)
            unique_files.append(f)

        filename = build_subject_pdf_filename(subject.name)
        new_storage_path = f"{user.id}/generated_pdfs/{subject.id}/{uuid.uuid4()}.pdf"

        try:
            page_count, pdf_size_bytes = _build_and_upload_consolidated_pdf(
                unique_files=unique_files,
                storage=storage,
                storage_path=new_storage_path,
                settings=active_settings,
            )
        except PDFBuildError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            ) from exc

        existing_pdf = db.scalar(
            select(GeneratedPDF).where(
                GeneratedPDF.subject_id == subject.id,
                GeneratedPDF.user_id == user.id,
            )
        )
        old_storage_path = existing_pdf.storage_path if existing_pdf is not None else None
        now = datetime.now(timezone.utc)

        if existing_pdf is None:
            pdf_record = GeneratedPDF(
                user_id=user.id,
                subject_id=subject.id,
                filename=filename,
                storage_path=new_storage_path,
                page_count=page_count,
                file_size_bytes=pdf_size_bytes,
                source_file_count=len(unique_files),
                status="ready",
                error_message=None,
                last_generated_at=now,
                created_at=now,
                updated_at=now,
            )
            db.add(pdf_record)
        else:
            pdf_record = existing_pdf
            pdf_record.filename = filename
            pdf_record.storage_path = new_storage_path
            pdf_record.page_count = page_count
            pdf_record.file_size_bytes = pdf_size_bytes
            pdf_record.source_file_count = len(unique_files)
            pdf_record.status = "ready"
            pdf_record.error_message = None
            pdf_record.last_generated_at = now
            pdf_record.updated_at = now

        subject.updated_at = now

        try:
            db.commit()
            db.refresh(pdf_record)
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            logger.error("DB commit failed after uploading %s: %s", new_storage_path, exc)
            try:
                storage.delete_objects([new_storage_path])
            except StorageError as cleanup_exc:
                logger.critical(
                    "Compensating cleanup FAILED for %s: %s",
                    new_storage_path,
                    cleanup_exc,
                )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to save generated PDF metadata. Previous PDF remains intact.",
            ) from exc

        # Clean up superseded PDF only after replacement is safely stored & committed
        if old_storage_path and old_storage_path != new_storage_path:
            try:
                storage.delete_objects([old_storage_path])
            except StorageError as old_exc:
                logger.warning(
                    "Superseded PDF cleanup failed for %s: %s",
                    old_storage_path,
                    old_exc,
                )

        return _to_pdf_response(
            pdf_record, subject.name, skipped_duplicates=skipped_duplicates
        )


def list_user_pdfs(db: Session, user: User) -> list[GeneratedPDFResponse]:
    """List all consolidated PDFs owned by the authenticated user."""
    rows = db.execute(
        select(GeneratedPDF, Subject.name)
        .join(Subject, GeneratedPDF.subject_id == Subject.id)
        .where(GeneratedPDF.user_id == user.id)
        .order_by(
            GeneratedPDF.last_generated_at.desc(),
            GeneratedPDF.updated_at.desc(),
        )
    ).all()

    return [_to_pdf_response(pdf, subject_name) for pdf, subject_name in rows]


def get_readable_pdf_content(
    db: Session,
    storage: BaseStorageService,
    user: User,
    pdf_id: uuid.UUID,
) -> tuple[GeneratedPDF, bytes]:
    """Verify PDF ownership or share permission and fetch raw PDF bytes from storage."""
    pdf = get_readable_pdf(db, pdf_id, user)
    if pdf.status != "ready":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No generated PDF is ready for this subject yet.",
        )

    try:
        content = storage.download_bytes(pdf.storage_path)
    except StorageObjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Generated PDF file could not be found in private storage.",
        ) from exc
    except StorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to retrieve generated PDF from private storage.",
        ) from exc

    return pdf, content
