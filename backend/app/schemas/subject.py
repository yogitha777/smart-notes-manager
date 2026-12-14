from datetime import datetime
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SubjectCreateRequest(BaseModel):
    """Payload to create a new personal subject."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=120)
    code: str | None = Field(default=None, max_length=40)
    description: str | None = Field(default=None, max_length=1000)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Subject name is required.")
        return cleaned

    @field_validator("code", "description")
    @classmethod
    def clean_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class SubjectUpdateRequest(BaseModel):
    """Payload to update an existing subject owned by the current user."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    code: str | None = Field(default=None, max_length=40)
    description: str | None = Field(default=None, max_length=1000)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Subject name cannot be blank.")
        return cleaned

    @field_validator("code", "description")
    @classmethod
    def clean_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class SubjectPdfSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    filename: str
    status: str
    page_count: int
    file_size_bytes: int = 0
    source_file_count: int = 0
    error_message: str | None = None
    last_generated_at: datetime | None = None


class SubjectFileSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    original_filename: str
    file_type: str
    file_size_bytes: int
    uploaded_at: datetime


class SubjectResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    code: str | None = None
    description: str | None = None
    file_count: int = 0
    pdf_count: int = 0
    created_at: datetime
    updated_at: datetime


class SubjectDetailResponse(SubjectResponse):
    is_owner: bool = True
    owner_name: str | None = None
    owner_email: str | None = None
    files: list[SubjectFileSummary] = Field(default_factory=list)
    generated_pdf: SubjectPdfSummary | None = None


class RecentNoteSummary(BaseModel):
    id: uuid.UUID
    subject_id: uuid.UUID
    subject_name: str
    original_filename: str
    file_type: str
    uploaded_at: datetime


class DashboardSummaryResponse(BaseModel):
    user_full_name: str
    current_semester: str | None = None
    total_subjects: int
    total_uploaded_files: int
    total_generated_pdfs: int
    recent_subjects: list[SubjectResponse] = Field(default_factory=list)
    recent_files: list[RecentNoteSummary] = Field(default_factory=list)
