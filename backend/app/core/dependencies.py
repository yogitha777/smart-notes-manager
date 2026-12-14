import uuid

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import decode_access_token
from app.models.generated_pdf import GeneratedPDF
from app.models.share import Share
from app.models.subject import Subject
from app.models.uploaded_file import UploadedFile
from app.models.user import User

bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Authenticate request via Bearer JWT and return the active User record."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_access_token(credentials.credentials)
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        user_id = uuid.UUID(str(payload["sub"]))
        token_version = int(payload["tv"])
    except (ValueError, KeyError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token payload.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.get(User, user_id)
    if user is None or user.token_version != token_version:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session is no longer valid. Please log in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user


def get_owned_subject(db: Session, subject_id: uuid.UUID, user: User) -> Subject:
    """Fetch a Subject only if it belongs to the authenticated user."""
    subject = db.get(Subject, subject_id)
    if subject is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Subject not found.",
        )
    if subject.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this subject.",
        )
    return subject


def get_owned_file(db: Session, file_id: uuid.UUID, user: User) -> UploadedFile:
    """Fetch an UploadedFile only if it belongs to the authenticated user."""
    uploaded_file = db.get(UploadedFile, file_id)
    if uploaded_file is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File not found.",
        )
    if uploaded_file.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this file.",
        )
    return uploaded_file


def get_owned_pdf(db: Session, pdf_id: uuid.UUID, user: User) -> GeneratedPDF:
    """Fetch a GeneratedPDF only if it belongs to the authenticated user."""
    pdf = db.get(GeneratedPDF, pdf_id)
    if pdf is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Generated PDF not found.",
        )
    if pdf.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this PDF.",
        )
    return pdf


def get_readable_subject(
    db: Session, subject_id: uuid.UUID, user: User
) -> tuple[Subject, bool]:
    """
    Fetch a Subject if the user is its owner OR has an active subject-level Share.
    Individual file/PDF shares do NOT grant subject-wide access.
    Returns (subject, is_owner).
    """
    subject = db.get(Subject, subject_id)
    if subject is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Subject not found.",
        )
    if subject.user_id == user.id:
        return subject, True

    has_share = db.scalar(
        select(Share.id).where(
            Share.recipient_id == user.id,
            Share.resource_type == "subject",
            Share.subject_id == subject.id,
        )
    )
    if has_share is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this subject.",
        )
    return subject, False


def get_readable_file(db: Session, file_id: uuid.UUID, user: User) -> UploadedFile:
    """
    Fetch an UploadedFile if the user owns it, holds a direct file Share,
    or holds a subject Share for its parent subject.
    """
    uploaded_file = db.get(UploadedFile, file_id)
    if uploaded_file is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File not found.",
        )
    if uploaded_file.user_id == user.id:
        return uploaded_file

    has_share = db.scalar(
        select(Share.id).where(
            Share.recipient_id == user.id,
            or_(
                (Share.resource_type == "file") & (Share.file_id == uploaded_file.id),
                (Share.resource_type == "subject")
                & (Share.subject_id == uploaded_file.subject_id),
            ),
        )
    )
    if has_share is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this file.",
        )
    return uploaded_file


def get_readable_pdf(db: Session, pdf_id: uuid.UUID, user: User) -> GeneratedPDF:
    """
    Fetch a GeneratedPDF if the user owns it, holds a direct PDF Share,
    or holds a subject Share for its parent subject.
    """
    pdf = db.get(GeneratedPDF, pdf_id)
    if pdf is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Generated PDF not found.",
        )
    if pdf.user_id == user.id:
        return pdf

    has_share = db.scalar(
        select(Share.id).where(
            Share.recipient_id == user.id,
            or_(
                (Share.resource_type == "pdf") & (Share.pdf_id == pdf.id),
                (Share.resource_type == "subject")
                & (Share.subject_id == pdf.subject_id),
            ),
        )
    )
    if has_share is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this PDF.",
        )
    return pdf
