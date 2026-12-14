from datetime import datetime, timezone
import uuid

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UploadedFile(Base):
    """Original uploaded note file (JPG, JPEG, PNG, or PDF) stored in private storage."""

    __tablename__ = "uploaded_files"
    __table_args__ = (
        Index("ix_uploaded_files_subject_uploaded", "subject_id", "uploaded_at"),
        Index("ix_uploaded_files_subject_hash", "subject_id", "sha256_hash"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    subject_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(512), unique=True, nullable=False)
    file_type: Mapped[str] = mapped_column(String(16), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, index=True
    )

    owner = relationship("User", back_populates="uploaded_files")
    subject = relationship("Subject", back_populates="uploaded_files")
    shares = relationship(
        "Share",
        back_populates="file",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
