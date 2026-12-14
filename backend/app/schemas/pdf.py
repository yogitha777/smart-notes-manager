from datetime import datetime
import uuid

from pydantic import BaseModel, ConfigDict


class GeneratedPDFResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    subject_id: uuid.UUID
    subject_name: str
    filename: str
    page_count: int
    file_size_bytes: int
    source_file_count: int
    skipped_duplicates: int = 0
    status: str
    error_message: str | None = None
    last_generated_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
