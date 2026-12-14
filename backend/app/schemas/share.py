from datetime import datetime
from typing import Literal
import uuid

from pydantic import BaseModel, ConfigDict, EmailStr, field_validator


class ShareCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recipient_email: EmailStr
    resource_type: Literal["subject", "file", "pdf"]
    resource_id: uuid.UUID

    @field_validator("recipient_email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return str(value).strip().lower()


class ShareSentResponse(BaseModel):
    id: uuid.UUID
    resource_type: Literal["subject", "file", "pdf"]
    resource_id: uuid.UUID
    resource_name: str
    subject_name: str
    recipient_id: uuid.UUID
    recipient_name: str
    recipient_email: str
    created_at: datetime


class SharedWithMeItem(BaseModel):
    share_id: uuid.UUID
    resource_type: Literal["subject", "file", "pdf"]
    resource_id: uuid.UUID
    resource_name: str
    subject_id: uuid.UUID
    subject_name: str
    file_type: str | None = None
    file_size_bytes: int | None = None
    page_count: int | None = None
    file_count: int | None = None
    has_ready_pdf: bool | None = None
    owner_id: uuid.UUID
    owner_name: str
    owner_email: str
    shared_at: datetime
