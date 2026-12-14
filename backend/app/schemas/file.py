from datetime import datetime
from typing import Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field


class UploadedFileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    subject_id: uuid.UUID
    original_filename: str
    file_type: str
    mime_type: str
    file_size_bytes: int
    sha256_hash: str
    sort_order: int
    uploaded_at: datetime
    is_duplicate: bool = False


class SubjectFilesDateGroup(BaseModel):
    date: str
    files: list[UploadedFileResponse] = Field(default_factory=list)


class SubjectFilesListResponse(BaseModel):
    subject_id: uuid.UUID
    subject_name: str
    total_files: int
    files: list[UploadedFileResponse] = Field(default_factory=list)
    groups: list[SubjectFilesDateGroup] = Field(default_factory=list)


class BatchUploadItemResult(BaseModel):
    filename: str
    status: Literal["uploaded", "failed"]
    file: UploadedFileResponse | None = None
    duplicate_warning: bool = False
    warning: str | None = None
    error: str | None = None


class BatchUploadResponse(BaseModel):
    subject_id: uuid.UUID
    total_submitted: int
    succeeded_count: int
    failed_count: int
    duplicate_count: int
    results: list[BatchUploadItemResult] = Field(default_factory=list)
