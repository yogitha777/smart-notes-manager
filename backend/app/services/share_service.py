from typing import Literal
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.dependencies import get_owned_file, get_owned_pdf, get_owned_subject
from app.models.generated_pdf import GeneratedPDF
from app.models.share import Share
from app.models.subject import Subject
from app.models.uploaded_file import UploadedFile
from app.models.user import User
from app.schemas.share import ShareCreateRequest, SharedWithMeItem, ShareSentResponse


def _resolve_target_metadata(
    db: Session, share: Share
) -> tuple[uuid.UUID, str, str, dict] | None:
    """
    Resolve target resource metadata for a Share record.
    Returns (resource_id, resource_name, subject_name, extra) or None if stale.
    """
    if share.resource_type == "subject" and share.subject_id is not None:
        subject = db.get(Subject, share.subject_id)
        if subject is None:
            return None
        file_count = int(
            db.scalar(
                select(func.count(UploadedFile.id)).where(
                    UploadedFile.subject_id == subject.id
                )
            )
            or 0
        )
        ready_pdf_id = db.scalar(
            select(GeneratedPDF.id).where(
                GeneratedPDF.subject_id == subject.id,
                GeneratedPDF.status == "ready",
            )
        )
        return (
            subject.id,
            subject.name,
            subject.name,
            {
                "subject_id": subject.id,
                "file_count": file_count,
                "has_ready_pdf": ready_pdf_id is not None,
            },
        )

    if share.resource_type == "file" and share.file_id is not None:
        uploaded = db.get(UploadedFile, share.file_id)
        if uploaded is None:
            return None
        subject = db.get(Subject, uploaded.subject_id)
        if subject is None:
            return None
        return (
            uploaded.id,
            uploaded.original_filename,
            subject.name,
            {
                "subject_id": subject.id,
                "file_type": uploaded.file_type,
                "file_size_bytes": uploaded.file_size_bytes,
            },
        )

    if share.resource_type == "pdf" and share.pdf_id is not None:
        pdf = db.get(GeneratedPDF, share.pdf_id)
        if pdf is None or pdf.status != "ready":
            return None
        subject = db.get(Subject, pdf.subject_id)
        if subject is None:
            return None
        return (
            pdf.id,
            pdf.filename,
            subject.name,
            {
                "subject_id": subject.id,
                "file_type": "pdf",
                "file_size_bytes": pdf.file_size_bytes,
                "page_count": pdf.page_count,
            },
        )

    return None


def create_share(
    db: Session, owner: User, payload: ShareCreateRequest
) -> ShareSentResponse:
    """Create an explicit sharing permission from owner to another registered user."""
    recipient = db.scalar(select(User).where(User.email == payload.recipient_email))
    if recipient is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No registered user found with that email address.",
        )

    if recipient.id == owner.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot share a resource with yourself.",
        )

    subject_id: uuid.UUID | None = None
    file_id: uuid.UUID | None = None
    pdf_id: uuid.UUID | None = None
    resource_name: str
    subject_name: str

    if payload.resource_type == "subject":
        subject = get_owned_subject(db, payload.resource_id, owner)
        subject_id = subject.id
        resource_name = subject.name
        subject_name = subject.name
        dup_filter = Share.subject_id == subject.id
    elif payload.resource_type == "file":
        uploaded = get_owned_file(db, payload.resource_id, owner)
        subject = db.get(Subject, uploaded.subject_id)
        file_id = uploaded.id
        resource_name = uploaded.original_filename
        subject_name = subject.name if subject is not None else "Unknown Subject"
        dup_filter = Share.file_id == uploaded.id
    else:
        pdf = get_owned_pdf(db, payload.resource_id, owner)
        if pdf.status != "ready":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Generate this PDF before sharing it.",
            )
        subject = db.get(Subject, pdf.subject_id)
        pdf_id = pdf.id
        resource_name = pdf.filename
        subject_name = subject.name if subject is not None else "Unknown Subject"
        dup_filter = Share.pdf_id == pdf.id

    existing = db.scalar(
        select(Share.id).where(
            Share.owner_id == owner.id,
            Share.recipient_id == recipient.id,
            Share.resource_type == payload.resource_type,
            dup_filter,
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This resource is already shared with that user.",
        )

    share = Share(
        owner_id=owner.id,
        recipient_id=recipient.id,
        resource_type=payload.resource_type,
        subject_id=subject_id,
        file_id=file_id,
        pdf_id=pdf_id,
    )
    db.add(share)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This resource is already shared with that user.",
        )
    db.refresh(share)

    return ShareSentResponse(
        id=share.id,
        resource_type=payload.resource_type,
        resource_id=payload.resource_id,
        resource_name=resource_name,
        subject_name=subject_name,
        recipient_id=recipient.id,
        recipient_name=recipient.full_name,
        recipient_email=recipient.email,
        created_at=share.created_at,
    )


def list_sent_shares(
    db: Session,
    owner: User,
    resource_type: Literal["subject", "file", "pdf"] | None = None,
    resource_id: uuid.UUID | None = None,
) -> list[ShareSentResponse]:
    """List active sharing permissions granted by the authenticated owner."""
    stmt = (
        select(Share, User)
        .join(User, Share.recipient_id == User.id)
        .where(Share.owner_id == owner.id)
        .order_by(Share.created_at.desc())
    )

    if resource_type is not None:
        stmt = stmt.where(Share.resource_type == resource_type)
    if resource_id is not None:
        if resource_type == "subject":
            stmt = stmt.where(Share.subject_id == resource_id)
        elif resource_type == "file":
            stmt = stmt.where(Share.file_id == resource_id)
        elif resource_type == "pdf":
            stmt = stmt.where(Share.pdf_id == resource_id)
        else:
            stmt = stmt.where(
                (Share.subject_id == resource_id)
                | (Share.file_id == resource_id)
                | (Share.pdf_id == resource_id)
            )

    rows = db.execute(stmt).all()
    items: list[ShareSentResponse] = []
    for share, recipient in rows:
        meta = _resolve_target_metadata(db, share)
        if meta is None:
            continue
        target_id, resource_name, subject_name, _extra = meta
        items.append(
            ShareSentResponse(
                id=share.id,
                resource_type=share.resource_type,  # type: ignore[arg-type]
                resource_id=target_id,
                resource_name=resource_name,
                subject_name=subject_name,
                recipient_id=recipient.id,
                recipient_name=recipient.full_name,
                recipient_email=recipient.email,
                created_at=share.created_at,
            )
        )
    return items


def list_received_shares(db: Session, recipient: User) -> list[SharedWithMeItem]:
    """List all active resources shared with the authenticated user."""
    rows = db.execute(
        select(Share, User)
        .join(User, Share.owner_id == User.id)
        .where(Share.recipient_id == recipient.id)
        .order_by(Share.created_at.desc())
    ).all()

    items: list[SharedWithMeItem] = []
    for share, owner in rows:
        meta = _resolve_target_metadata(db, share)
        if meta is None:
            continue
        target_id, resource_name, subject_name, extra = meta
        items.append(
            SharedWithMeItem(
                share_id=share.id,
                resource_type=share.resource_type,  # type: ignore[arg-type]
                resource_id=target_id,
                resource_name=resource_name,
                subject_id=extra["subject_id"],
                subject_name=subject_name,
                file_type=extra.get("file_type"),
                file_size_bytes=extra.get("file_size_bytes"),
                page_count=extra.get("page_count"),
                file_count=extra.get("file_count"),
                has_ready_pdf=extra.get("has_ready_pdf"),
                owner_id=owner.id,
                owner_name=owner.full_name,
                owner_email=owner.email,
                shared_at=share.created_at,
            )
        )
    return items


def revoke_share(db: Session, owner: User, share_id: uuid.UUID) -> None:
    """Revoke an existing share permission; strictly restricted to the resource owner."""
    share = db.get(Share, share_id)
    if share is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sharing permission not found.",
        )
    if share.owner_id != owner.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the resource owner can revoke sharing permissions.",
        )

    db.delete(share)
    db.commit()
