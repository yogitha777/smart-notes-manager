from datetime import datetime, timezone
import uuid

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Share(Base):
    """Explicit sharing grant from an owner to another registered user."""

    __tablename__ = "shares"
    __table_args__ = (
        CheckConstraint("owner_id != recipient_id", name="ck_shares_not_self"),
        CheckConstraint(
            "("
            "(resource_type = 'subject' AND subject_id IS NOT NULL AND file_id IS NULL AND pdf_id IS NULL) OR "
            "(resource_type = 'file' AND file_id IS NOT NULL AND subject_id IS NULL AND pdf_id IS NULL) OR "
            "(resource_type = 'pdf' AND pdf_id IS NOT NULL AND subject_id IS NULL AND file_id IS NULL)"
            ")",
            name="ck_shares_valid_target",
        ),
        Index(
            "ix_shares_unique_subject",
            "owner_id",
            "recipient_id",
            "subject_id",
            unique=True,
            postgresql_where=text("subject_id IS NOT NULL"),
            sqlite_where=text("subject_id IS NOT NULL"),
        ),
        Index(
            "ix_shares_unique_file",
            "owner_id",
            "recipient_id",
            "file_id",
            unique=True,
            postgresql_where=text("file_id IS NOT NULL"),
            sqlite_where=text("file_id IS NOT NULL"),
        ),
        Index(
            "ix_shares_unique_pdf",
            "owner_id",
            "recipient_id",
            "pdf_id",
            unique=True,
            postgresql_where=text("pdf_id IS NOT NULL"),
            sqlite_where=text("pdf_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    recipient_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    resource_type: Mapped[str] = mapped_column(String(16), nullable=False)
    subject_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("subjects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    file_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("uploaded_files.id", ondelete="CASCADE"), nullable=True, index=True
    )
    pdf_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("generated_pdfs.id", ondelete="CASCADE"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    owner = relationship("User", foreign_keys=[owner_id], back_populates="shares_sent")
    recipient = relationship(
        "User", foreign_keys=[recipient_id], back_populates="shares_received"
    )
    subject = relationship("Subject", back_populates="shares")
    file = relationship("UploadedFile", back_populates="shares")
    pdf = relationship("GeneratedPDF", back_populates="shares")
