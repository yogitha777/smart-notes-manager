from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import io
import logging
from pathlib import Path
import re
import uuid

from fastapi import HTTPException, UploadFile, status
from PIL import Image, UnidentifiedImageError
from pypdf import PdfReader
from pypdf.errors import FileNotDecryptedError, PdfReadError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.dependencies import (
    get_owned_file,
    get_owned_subject,
    get_readable_file,
    get_readable_subject,
)
from app.models.subject import Subject
from app.models.uploaded_file import UploadedFile
from app.models.user import User
from app.schemas.file import (
    BatchUploadItemResult,
    BatchUploadResponse,
    SubjectFilesDateGroup,
    SubjectFilesListResponse,
    UploadedFileResponse,
)
from app.services.storage_service import (
    BaseStorageService,
    StorageError,
    StorageObjectNotFoundError,
)

logger = logging.getLogger(__name__)

_ALLOWED_EXTENSIONS: dict[str, str] = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "pdf": "application/pdf",
}
_UPLOAD_CHUNK_SIZE = 64 * 1024  # 64 KiB bounded read chunks


def sanitize_display_filename(raw_filename: str | None) -> str:
    """Strip directory components and unsafe control characters from display filenames."""
    base = Path(raw_filename or "").name
    cleaned = re.sub(r"[\x00-\x1f\x7f<>:\"/\\|?*]+", "_", base).strip(" .")
    if not cleaned:
        return "untitled_note"
    return cleaned[:255]


def _read_upload_bounded(
    upload: UploadFile,
    *,
    max_file_bytes: int,
    max_file_mb: int,
    max_batch_bytes: int,
    max_batch_mb: int,
    batch_bytes_used: int,
) -> bytes:
    """Read an uploaded file in bounded chunks without buffering oversized payloads."""
    chunks: list[bytes] = []
    total_read = 0
    try:
        upload.file.seek(0)
    except OSError:
        pass

    while True:
        chunk = upload.file.read(_UPLOAD_CHUNK_SIZE)
        if not chunk:
            break
        total_read += len(chunk)
        if total_read > max_file_bytes:
            raise ValueError(f"File exceeds the {max_file_mb} MB size limit.")
        if batch_bytes_used + total_read > max_batch_bytes:
            raise ValueError(
                f"Combined upload batch exceeds the {max_batch_mb} MB limit."
            )
        chunks.append(chunk)

    return b"".join(chunks)


def _validate_image_dimensions(img: Image.Image, max_image_pixels: int) -> None:
    """Reject empty or decompression-bomb image dimensions before pixel decoding."""
    width, height = img.size
    if width <= 0 or height <= 0:
        raise ValueError("Image has invalid zero dimensions.")
    if width * height > max_image_pixels:
        raise ValueError(
            f"Image resolution exceeds the maximum allowed {max_image_pixels:,} pixels."
        )


def _validate_file_content(
    filename: str,
    content: bytes,
    max_bytes: int,
    max_image_pixels: int = 25_000_000,
) -> tuple[str, str]:
    """
    Validate extension, file size, magic bytes, and structural readability.
    Returns (normalized_file_type, canonical_mime_type).
    Raises ValueError with a user-facing message when invalid.
    """
    if len(content) == 0:
        raise ValueError("File is empty (0 bytes).")
    if len(content) > max_bytes:
        max_mb = max_bytes // (1024 * 1024)
        raise ValueError(f"File exceeds the {max_mb} MB size limit.")

    ext = Path(filename).suffix.lower().lstrip(".")
    if ext not in _ALLOWED_EXTENSIONS:
        raise ValueError(
            "Unsupported file type. Only JPG, JPEG, PNG, and PDF files are allowed."
        )

    canonical_mime = _ALLOWED_EXTENSIONS[ext]

    if ext in {"jpg", "jpeg"}:
        if not content.startswith(b"\xff\xd8\xff"):
            raise ValueError("File content does not match a valid JPEG image.")
        try:
            with Image.open(io.BytesIO(content)) as img:
                if img.format != "JPEG":
                    raise ValueError("File content is not a valid JPEG image.")
                _validate_image_dimensions(img, max_image_pixels)
                img.verify()
        except Image.DecompressionBombError as exc:
            raise ValueError(
                "Image exceeds maximum safe pixel dimensions (decompression bomb protection)."
            ) from exc
        except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
            if isinstance(exc, ValueError) and (
                "valid JPEG" in str(exc)
                or "dimensions" in str(exc)
                or "resolution" in str(exc)
            ):
                raise
            raise ValueError("Corrupted or invalid JPEG image file.") from exc
        return ext, canonical_mime

    if ext == "png":
        if not content.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("File content does not match a valid PNG image.")
        try:
            with Image.open(io.BytesIO(content)) as img:
                if img.format != "PNG":
                    raise ValueError("File content is not a valid PNG image.")
                _validate_image_dimensions(img, max_image_pixels)
                img.verify()
        except Image.DecompressionBombError as exc:
            raise ValueError(
                "Image exceeds maximum safe pixel dimensions (decompression bomb protection)."
            ) from exc
        except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
            if isinstance(exc, ValueError) and (
                "valid PNG" in str(exc)
                or "dimensions" in str(exc)
                or "resolution" in str(exc)
            ):
                raise
            raise ValueError("Corrupted or invalid PNG image file.") from exc
        return ext, canonical_mime

    # PDF validation
    header_window = content[:1024]
    if b"%PDF-" not in header_window:
        raise ValueError("File content does not match a valid PDF document.")
    try:
        reader = PdfReader(io.BytesIO(content))
        if reader.is_encrypted:
            raise ValueError("Encrypted or password-protected PDF files are not supported.")
        if len(reader.pages) < 1:
            raise ValueError("PDF document contains no pages.")
    except (FileNotDecryptedError,) as exc:
        raise ValueError(
            "Encrypted or password-protected PDF files are not supported."
        ) from exc
    except (PdfReadError, Exception) as exc:  # noqa: BLE001
        if isinstance(exc, ValueError) and (
            "contains no pages" in str(exc) or "Encrypted or password-protected" in str(exc)
        ):
            raise
        raise ValueError("Corrupted or unreadable PDF document.") from exc

    return "pdf", canonical_mime


def _compute_duplicate_ids(files: list[UploadedFile]) -> set[uuid.UUID]:
    """Identify files whose SHA-256 already appeared earlier in the same subject."""
    chronological = sorted(
        files, key=lambda f: (f.uploaded_at, f.sort_order, str(f.id))
    )
    seen: set[str] = set()
    duplicates: set[uuid.UUID] = set()
    for item in chronological:
        if item.sha256_hash in seen:
            duplicates.add(item.id)
        else:
            seen.add(item.sha256_hash)
    return duplicates


def list_subject_files(
    db: Session, user: User, subject_id: uuid.UUID
) -> SubjectFilesListResponse:
    """
    List uploaded files for an owned or subject-shared subject,
    organized newest-first and grouped by date.
    """
    subject, _is_owner = get_readable_subject(db, subject_id, user)
    files = list(
        db.scalars(
            select(UploadedFile)
            .where(UploadedFile.subject_id == subject.id)
            .order_by(
                UploadedFile.uploaded_at.desc(),
                UploadedFile.sort_order.desc(),
                UploadedFile.id.desc(),
            )
        ).all()
    )

    duplicate_ids = _compute_duplicate_ids(files)
    items: list[UploadedFileResponse] = []
    grouped: dict[str, list[UploadedFileResponse]] = defaultdict(list)

    for f in files:
        dto = UploadedFileResponse(
            id=f.id,
            subject_id=f.subject_id,
            original_filename=f.original_filename,
            file_type=f.file_type,
            mime_type=f.mime_type,
            file_size_bytes=f.file_size_bytes,
            sha256_hash=f.sha256_hash,
            sort_order=f.sort_order,
            uploaded_at=f.uploaded_at,
            is_duplicate=f.id in duplicate_ids,
        )
        items.append(dto)
        dt = (
            f.uploaded_at.replace(tzinfo=timezone.utc)
            if f.uploaded_at.tzinfo is None
            else f.uploaded_at.astimezone(timezone.utc)
        )
        grouped[dt.date().isoformat()].append(dto)

    groups = [
        SubjectFilesDateGroup(date=date_str, files=date_files)
        for date_str, date_files in grouped.items()
    ]

    return SubjectFilesListResponse(
        subject_id=subject.id,
        subject_name=subject.name,
        total_files=len(items),
        files=items,
        groups=groups,
    )


def upload_files_to_subject(
    db: Session,
    storage: BaseStorageService,
    settings: Settings,
    user: User,
    subject_id: uuid.UUID,
    uploads: list[UploadFile],
) -> BatchUploadResponse:
    """
    Validate and upload multiple files into private storage for an owned subject.
    Each file returns an explicit per-file status; DB failures trigger compensating
    cleanup of the uploaded storage object so no orphaned files remain.
    """
    subject = get_owned_subject(db, subject_id, user)

    if not uploads:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Please select at least one file to upload.",
        )

    if len(uploads) > settings.MAX_FILES_PER_UPLOAD:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Too many files in a single upload. Maximum allowed is "
                f"{settings.MAX_FILES_PER_UPLOAD} files."
            ),
        )

    existing_hashes = set(
        db.scalars(
            select(UploadedFile.sha256_hash).where(
                UploadedFile.subject_id == subject.id,
                UploadedFile.user_id == user.id,
            )
        ).all()
    )
    next_sort_order = int(
        db.scalar(
            select(func.coalesce(func.max(UploadedFile.sort_order), 0)).where(
                UploadedFile.subject_id == subject.id
            )
        )
        or 0
    )

    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    max_batch_bytes = settings.MAX_BATCH_UPLOAD_SIZE_MB * 1024 * 1024
    batch_bytes_used = 0
    results: list[BatchUploadItemResult] = []
    succeeded_count = 0
    failed_count = 0
    duplicate_count = 0

    for upload in uploads:
        display_name = sanitize_display_filename(upload.filename)
        try:
            content = _read_upload_bounded(
                upload,
                max_file_bytes=max_bytes,
                max_file_mb=settings.MAX_UPLOAD_SIZE_MB,
                max_batch_bytes=max_batch_bytes,
                max_batch_mb=settings.MAX_BATCH_UPLOAD_SIZE_MB,
                batch_bytes_used=batch_bytes_used,
            )
        except ValueError as exc:
            results.append(
                BatchUploadItemResult(
                    filename=display_name,
                    status="failed",
                    error=str(exc),
                )
            )
            failed_count += 1
            continue
        except Exception as exc:  # noqa: BLE001
            results.append(
                BatchUploadItemResult(
                    filename=display_name,
                    status="failed",
                    error=f"Unable to read uploaded file stream: {exc}",
                )
            )
            failed_count += 1
            continue

        batch_bytes_used += len(content)

        try:
            file_type, mime_type = _validate_file_content(
                display_name,
                content,
                max_bytes,
                max_image_pixels=settings.MAX_IMAGE_PIXELS,
            )
        except ValueError as exc:
            results.append(
                BatchUploadItemResult(
                    filename=display_name,
                    status="failed",
                    error=str(exc),
                )
            )
            failed_count += 1
            continue

        sha256_digest = hashlib.sha256(content).hexdigest()
        is_duplicate = sha256_digest in existing_hashes
        storage_path = f"{user.id}/{subject.id}/{uuid.uuid4()}.{file_type}"

        try:
            storage.upload_bytes(storage_path, content, mime_type)
        except StorageError as exc:
            results.append(
                BatchUploadItemResult(
                    filename=display_name,
                    status="failed",
                    error=str(exc),
                )
            )
            failed_count += 1
            continue

        next_sort_order += 1
        now = datetime.now(timezone.utc)
        record = UploadedFile(
            user_id=user.id,
            subject_id=subject.id,
            original_filename=display_name,
            storage_path=storage_path,
            file_type=file_type,
            mime_type=mime_type,
            file_size_bytes=len(content),
            sha256_hash=sha256_digest,
            sort_order=next_sort_order,
            uploaded_at=now,
        )

        try:
            db.add(record)
            subject.updated_at = now
            db.commit()
            db.refresh(record)
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            logger.error(
                "DB persistence failed after storage upload for %s: %s",
                storage_path,
                exc,
            )
            try:
                storage.delete_objects([storage_path])
            except StorageError as cleanup_exc:
                logger.critical(
                    "Compensating storage cleanup FAILED for %s: %s",
                    storage_path,
                    cleanup_exc,
                )
            results.append(
                BatchUploadItemResult(
                    filename=display_name,
                    status="failed",
                    error="Failed to save file metadata; uploaded storage object was rolled back.",
                )
            )
            failed_count += 1
            continue

        existing_hashes.add(sha256_digest)
        succeeded_count += 1
        warning_msg: str | None = None
        if is_duplicate:
            duplicate_count += 1
            warning_msg = (
                "Duplicate content detected: an identical file already exists in this "
                "subject. Original file kept; duplicate will be skipped during PDF generation."
            )

        results.append(
            BatchUploadItemResult(
                filename=display_name,
                status="uploaded",
                file=UploadedFileResponse(
                    id=record.id,
                    subject_id=record.subject_id,
                    original_filename=record.original_filename,
                    file_type=record.file_type,
                    mime_type=record.mime_type,
                    file_size_bytes=record.file_size_bytes,
                    sha256_hash=record.sha256_hash,
                    sort_order=record.sort_order,
                    uploaded_at=record.uploaded_at,
                    is_duplicate=is_duplicate,
                ),
                duplicate_warning=is_duplicate,
                warning=warning_msg,
            )
        )

    return BatchUploadResponse(
        subject_id=subject.id,
        total_submitted=len(uploads),
        succeeded_count=succeeded_count,
        failed_count=failed_count,
        duplicate_count=duplicate_count,
        results=results,
    )


def get_readable_file_content(
    db: Session,
    storage: BaseStorageService,
    user: User,
    file_id: uuid.UUID,
) -> tuple[UploadedFile, bytes]:
    """Fetch file metadata and raw bytes after verifying ownership or active share."""
    uploaded = get_readable_file(db, file_id, user)
    try:
        content = storage.download_bytes(uploaded.storage_path)
    except StorageObjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Stored file content could not be found.",
        ) from exc
    except StorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to retrieve file from private storage.",
        ) from exc
    return uploaded, content


def delete_uploaded_file(
    db: Session,
    storage: BaseStorageService,
    user: User,
    file_id: uuid.UUID,
) -> None:
    """
    Delete a single uploaded file using storage-first cleanup so a storage failure
    never leaves an orphaned object behind after removing the DB record.
    """
    uploaded = get_owned_file(db, file_id, user)
    try:
        storage.delete_objects([uploaded.storage_path])
    except StorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to delete file from private storage. Database record was preserved.",
        ) from exc

    subject = db.get(Subject, uploaded.subject_id)
    db.delete(uploaded)
    if subject is not None:
        subject.updated_at = datetime.now(timezone.utc)
    db.commit()
