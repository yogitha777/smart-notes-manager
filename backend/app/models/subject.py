from datetime import datetime, timezone
import uuid

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Subject(Base):
    """Academic subject owned by a single user."""

    __tablename__ = "subjects"
    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_subjects_user_name"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    owner = relationship("User", back_populates="subjects")
    uploaded_files = relationship(
        "UploadedFile",
        back_populates="subject",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    generated_pdf = relationship(
        "GeneratedPDF",
        back_populates="subject",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    shares = relationship(
        "Share",
        back_populates="subject",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
