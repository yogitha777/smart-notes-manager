from datetime import datetime, timezone
from typing import Literal
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.dependencies import get_owned_subject, get_readable_subject
from app.models.generated_pdf import GeneratedPDF
from app.models.subject import Subject
from app.models.uploaded_file import UploadedFile
from app.models.user import User
from app.schemas.subject import (
    DashboardSummaryResponse,
    RecentNoteSummary,
    SubjectCreateRequest,
    SubjectDetailResponse,
    SubjectFileSummary,
    SubjectPdfSummary,
    SubjectResponse,
    SubjectUpdateRequest,
)
from app.services.storage_service import BaseStorageService, StorageError


def _check_duplicate_subject_name(
    db: Session,
    user_id: uuid.UUID,
    name: str,
    exclude_subject_id: uuid.UUID | None = None,
) -> None:
    """Enforce case-insensitive unique subject names per user."""
    stmt = select(Subject.id).where(
        Subject.user_id == user_id,
        func.lower(Subject.name) == name.lower(),
    )
    if exclude_subject_id is not None:
        stmt = stmt.where(Subject.id != exclude_subject_id)

    if db.scalar(stmt) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You already have a subject with this name.",
        )


def _get_subject_counts(
    db: Session, user_id: uuid.UUID, subject_ids: list[uuid.UUID]
) -> tuple[dict[uuid.UUID, int], dict[uuid.UUID, int]]:
    """Aggregate uploaded file counts and ready PDF counts per subject without N+1 queries."""
    if not subject_ids:
        return {}, {}

    file_rows = db.execute(
        select(UploadedFile.subject_id, func.count(UploadedFile.id))
        .where(
            UploadedFile.user_id == user_id,
            UploadedFile.subject_id.in_(subject_ids),
        )
        .group_by(UploadedFile.subject_id)
    ).all()
    file_counts = {row[0]: int(row[1]) for row in file_rows}

    pdf_rows = db.execute(
        select(GeneratedPDF.subject_id, func.count(GeneratedPDF.id))
        .where(
            GeneratedPDF.user_id == user_id,
            GeneratedPDF.status == "ready",
            GeneratedPDF.subject_id.in_(subject_ids),
        )
        .group_by(GeneratedPDF.subject_id)
    ).all()
    pdf_counts = {row[0]: int(row[1]) for row in pdf_rows}

    return file_counts, pdf_counts


def _to_subject_response(
    subject: Subject, file_count: int = 0, pdf_count: int = 0
) -> SubjectResponse:
    return SubjectResponse(
        id=subject.id,
        name=subject.name,
        code=subject.code,
        description=subject.description,
        file_count=file_count,
        pdf_count=pdf_count,
        created_at=subject.created_at,
        updated_at=subject.updated_at,
    )


def list_subjects(
    db: Session,
    user: User,
    sort_by: Literal["recent", "alphabetical"] = "recent",
    search: str | None = None,
) -> list[SubjectResponse]:
    """List all subjects belonging to the authenticated user."""
    stmt = select(Subject).where(Subject.user_id == user.id)

    if search and search.strip():
        escaped = (
            search.strip()
            .replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        pattern = f"%{escaped}%"
        stmt = stmt.where(
            Subject.name.ilike(pattern, escape="\\")
            | Subject.description.ilike(pattern, escape="\\")
        )

    if sort_by == "alphabetical":
        stmt = stmt.order_by(func.lower(Subject.name).asc(), Subject.created_at.asc())
    else:
        stmt = stmt.order_by(Subject.updated_at.desc(), Subject.created_at.desc())

    subjects = list(db.scalars(stmt).all())
    file_counts, pdf_counts = _get_subject_counts(
        db, user.id, [s.id for s in subjects]
    )

    return [
        _to_subject_response(
            subject,
            file_count=file_counts.get(subject.id, 0),
            pdf_count=pdf_counts.get(subject.id, 0),
        )
        for subject in subjects
    ]


def create_subject(
    db: Session, user: User, payload: SubjectCreateRequest
) -> SubjectResponse:
    """Create a new subject owned by the authenticated user."""
    _check_duplicate_subject_name(db, user.id, payload.name)

    subject = Subject(
        user_id=user.id,
        name=payload.name,
        code=payload.code,
        description=payload.description,
    )
    db.add(subject)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You already have a subject with this name.",
        )
    db.refresh(subject)
    return _to_subject_response(subject, file_count=0, pdf_count=0)


def get_subject_detail(
    db: Session, user: User, subject_id: uuid.UUID
) -> SubjectDetailResponse:
    """
    Return subject details, associated files, and generated PDF metadata for the owner
    or an authorized subject-share recipient.
    """
    subject, is_owner = get_readable_subject(db, subject_id, user)
    owner = user if is_owner else db.get(User, subject.user_id)

    files = list(
        db.scalars(
            select(UploadedFile)
            .where(UploadedFile.subject_id == subject.id)
            .order_by(UploadedFile.uploaded_at.desc(), UploadedFile.id.desc())
        ).all()
    )
    generated_pdf = db.scalar(
        select(GeneratedPDF).where(GeneratedPDF.subject_id == subject.id)
    )

    pdf_count = 1 if (generated_pdf is not None and generated_pdf.status == "ready") else 0

    return SubjectDetailResponse(
        id=subject.id,
        name=subject.name,
        code=subject.code,
        description=subject.description,
        file_count=len(files),
        pdf_count=pdf_count,
        created_at=subject.created_at,
        updated_at=subject.updated_at,
        is_owner=is_owner,
        owner_name=owner.full_name if owner is not None else None,
        owner_email=owner.email if owner is not None else None,
        files=[SubjectFileSummary.model_validate(f) for f in files],
        generated_pdf=(
            SubjectPdfSummary.model_validate(generated_pdf)
            if generated_pdf is not None
            else None
        ),
    )


def update_subject(
    db: Session,
    user: User,
    subject_id: uuid.UUID,
    payload: SubjectUpdateRequest,
) -> SubjectResponse:
    """Update a subject's name, code, or description for its owner."""
    subject = get_owned_subject(db, subject_id, user)
    fields_set = payload.model_fields_set

    if "name" in fields_set and payload.name is not None:
        _check_duplicate_subject_name(
            db, user.id, payload.name, exclude_subject_id=subject.id
        )
        subject.name = payload.name

    if "code" in fields_set:
        subject.code = payload.code

    if "description" in fields_set:
        subject.description = payload.description

    subject.updated_at = datetime.now(timezone.utc)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You already have a subject with this name.",
        )
    db.refresh(subject)

    file_counts, pdf_counts = _get_subject_counts(db, user.id, [subject.id])
    return _to_subject_response(
        subject,
        file_count=file_counts.get(subject.id, 0),
        pdf_count=pdf_counts.get(subject.id, 0),
    )


def delete_subject(
    db: Session,
    storage: BaseStorageService,
    user: User,
    subject_id: uuid.UUID,
) -> None:
    """
    Delete a subject owned by the authenticated user.
    Removes associated objects from private storage BEFORE deleting the DB row
    so storage failures never orphan files.
    """
    subject = get_owned_subject(db, subject_id, user)

    file_paths = list(
        db.scalars(
            select(UploadedFile.storage_path).where(
                UploadedFile.subject_id == subject.id,
                UploadedFile.user_id == user.id,
            )
        ).all()
    )
    pdf_paths = list(
        db.scalars(
            select(GeneratedPDF.storage_path).where(
                GeneratedPDF.subject_id == subject.id,
                GeneratedPDF.user_id == user.id,
            )
        ).all()
    )
    all_paths = [p for p in [*file_paths, *pdf_paths] if p]

    if all_paths:
        try:
            storage.delete_objects(all_paths)
        except StorageError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Unable to remove associated files from private storage. Subject was not deleted.",
            ) from exc

    db.delete(subject)
    db.commit()


def get_dashboard_summary(db: Session, user: User) -> DashboardSummaryResponse:
    """Return live dashboard counts, recent subjects, and recent uploaded notes."""
    total_subjects = int(
        db.scalar(
            select(func.count(Subject.id)).where(Subject.user_id == user.id)
        )
        or 0
    )
    total_uploaded_files = int(
        db.scalar(
            select(func.count(UploadedFile.id)).where(UploadedFile.user_id == user.id)
        )
        or 0
    )
    total_generated_pdfs = int(
        db.scalar(
            select(func.count(GeneratedPDF.id)).where(
                GeneratedPDF.user_id == user.id,
                GeneratedPDF.status == "ready",
            )
        )
        or 0
    )

    recent_subjects_rows = list(
        db.scalars(
            select(Subject)
            .where(Subject.user_id == user.id)
            .order_by(Subject.updated_at.desc(), Subject.created_at.desc())
            .limit(6)
        ).all()
    )
    file_counts, pdf_counts = _get_subject_counts(
        db, user.id, [s.id for s in recent_subjects_rows]
    )
    recent_subjects = [
        _to_subject_response(
            s,
            file_count=file_counts.get(s.id, 0),
            pdf_count=pdf_counts.get(s.id, 0),
        )
        for s in recent_subjects_rows
    ]

    recent_file_rows = db.execute(
        select(UploadedFile, Subject.name)
        .join(Subject, UploadedFile.subject_id == Subject.id)
        .where(UploadedFile.user_id == user.id)
        .order_by(UploadedFile.uploaded_at.desc(), UploadedFile.id.desc())
        .limit(5)
    ).all()

    recent_files = [
        RecentNoteSummary(
            id=uploaded.id,
            subject_id=uploaded.subject_id,
            subject_name=subject_name,
            original_filename=uploaded.original_filename,
            file_type=uploaded.file_type,
            uploaded_at=uploaded.uploaded_at,
        )
        for uploaded, subject_name in recent_file_rows
    ]

    return DashboardSummaryResponse(
        user_full_name=user.full_name,
        current_semester=user.current_semester,
        total_subjects=total_subjects,
        total_uploaded_files=total_uploaded_files,
        total_generated_pdfs=total_generated_pdfs,
        recent_subjects=recent_subjects,
        recent_files=recent_files,
    )
