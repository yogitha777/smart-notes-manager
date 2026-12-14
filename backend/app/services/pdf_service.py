from datetime import datetime, timezone
import io
import logging
from pathlib import Path
import re
import tempfile
import uuid

from fastapi import HTTPException, status
from PIL import Image, ImageOps, UnidentifiedImageError
import pymupdf
from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.orm import Session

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
)

logger = logging.getLogger(__name__)

# Standard A4 dimensions in PDF points (1 inch = 72 pt)
_A4_PORTRAIT_W = 595.0
_A4_PORTRAIT_H = 842.0
_PAGE_MARGIN_PT = 24.0
_ELIGIBLE_TYPES = ("jpg", "jpeg", "png", "pdf")


class PDFBuildError(Exception):
    """Raised when source files cannot be converted or merged into a PDF."""


def build_subject_pdf_filename(subject_name: str) -> str:
    """Create a predictable, filesystem-safe consolidated PDF filename for a subject."""
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", subject_name.strip()).strip("_")
    slug = re.sub(r"_+", "_", slug)
    if not slug:
        slug = "Subject"
    return f"{slug[:180]}_Notes.pdf"


def _prepare_image_file(
    raw_bytes: bytes, file_type: str, target_path: Path
) -> tuple[int, int]:
    """
    Normalize EXIF orientation and transparency onto an RGB canvas, write to a
    temporary image file, and return (width, height) in pixels.
    """
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode in ("RGBA", "LA") or (
                img.mode == "P" and "transparency" in img.info
            ):
                rgba = img.convert("RGBA")
                background = Image.new("RGB", rgba.size, (255, 255, 255))
                background.paste(rgba, mask=rgba.split()[-1])
                rgb_img = background
            elif img.mode != "RGB":
                rgb_img = img.convert("RGB")
            else:
                rgb_img = img

            width, height = rgb_img.size
            if width <= 0 or height <= 0:
                raise PDFBuildError("Image has invalid zero dimensions.")

            if file_type == "png":
                rgb_img.save(target_path, format="PNG", optimize=True)
            else:
                rgb_img.save(target_path, format="JPEG", quality=92, optimize=True)
            return width, height
    except PDFBuildError:
        raise
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise PDFBuildError(f"Unable to process image: {exc}") from exc


def _build_consolidated_pdf_bytes(
    sources: list[tuple[UploadedFile, bytes]],
) -> tuple[bytes, int]:
    """
    Combine ordered image and PDF byte payloads into a single PDF document inside
    an automatically cleaned temporary directory.
    Returns (pdf_bytes, page_count).
    """
    with tempfile.TemporaryDirectory(prefix="smart_notes_pdf_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        out_doc = pymupdf.open()
        try:
            for idx, (file_row, raw_bytes) in enumerate(sources):
                if file_row.file_type in ("jpg", "jpeg", "png"):
                    ext = "png" if file_row.file_type == "png" else "jpg"
                    img_tmp = tmp_dir / f"img_{idx}.{ext}"
                    img_w, img_h = _prepare_image_file(
                        raw_bytes, file_row.file_type, img_tmp
                    )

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
                elif file_row.file_type == "pdf":
                    src_doc = None
                    try:
                        src_doc = pymupdf.open(stream=raw_bytes, filetype="pdf")
                        if src_doc.needs_pass:
                            raise PDFBuildError(
                                f"Encrypted PDF cannot be merged: {file_row.original_filename}"
                            )
                        if src_doc.page_count < 1:
                            raise PDFBuildError(
                                f"PDF contains no pages: {file_row.original_filename}"
                            )
                        out_doc.insert_pdf(src_doc)
                    except PDFBuildError:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        raise PDFBuildError(
                            f"Failed to read PDF '{file_row.original_filename}': {exc}"
                        ) from exc
                    finally:
                        if src_doc is not None:
                            src_doc.close()

            if out_doc.page_count < 1:
                raise PDFBuildError("Consolidated PDF produced zero pages.")

            output_path = tmp_dir / "consolidated.pdf"
            out_doc.save(str(output_path), garbage=4, deflate=True)
        finally:
            out_doc.close()

        # Verify output PDF readability and exact page count
        reader = PdfReader(str(output_path))
        page_count = len(reader.pages)
        if page_count < 1:
            raise PDFBuildError("Generated PDF verification failed (0 pages).")

        return output_path.read_bytes(), page_count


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
) -> GeneratedPDFResponse:
    """
    Manually build or rebuild the single consolidated PDF for an owned subject.

    Ordering rule: uploaded_at ASC, sort_order ASC, id ASC.
    Duplicate exclusion: keeps first occurrence per SHA-256 hash within the subject.
    Failure safety: never deletes the previous valid PDF until the replacement PDF
    has been generated, uploaded to storage, and committed to the database.
    """
    subject = get_owned_subject(db, subject_id, user)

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

    # Download original files from private storage without modifying them
    sources: list[tuple[UploadedFile, bytes]] = []
    for f in unique_files:
        try:
            raw_bytes = storage.download_bytes(f.storage_path)
        except StorageObjectNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Source file '{f.original_filename}' is missing from private storage.",
            ) from exc
        except StorageError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Unable to read '{f.original_filename}' from private storage.",
            ) from exc
        sources.append((f, raw_bytes))

    # Build consolidated PDF in temp directory
    try:
        pdf_bytes, page_count = _build_consolidated_pdf_bytes(sources)
    except PDFBuildError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    # Upload replacement PDF under a fresh UUID key in dedicated generated_pdfs namespace
    filename = build_subject_pdf_filename(subject.name)
    new_storage_path = f"{user.id}/generated_pdfs/{subject.id}/{uuid.uuid4()}.pdf"

    try:
        storage.upload_bytes(new_storage_path, pdf_bytes, "application/pdf")
    except StorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to store generated PDF in private storage. Any previous PDF was preserved.",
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
            file_size_bytes=len(pdf_bytes),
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
        pdf_record.file_size_bytes = len(pdf_bytes)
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
