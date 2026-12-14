from datetime import datetime
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator


class UserSearchResult(BaseModel):
    """Minimal safe user fields exposed when searching for share recipients."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    full_name: str
    email: str


class UserResponse(BaseModel):
    """Public profile fields returned for the authenticated user."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    full_name: str
    email: str
    current_semester: str | None = None
    created_at: datetime
    updated_at: datetime


class UserUpdateRequest(BaseModel):
    """Allowed profile fields a user can update in Settings."""

    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    current_semester: str | None = Field(default=None, max_length=80)

    @field_validator("full_name")
    @classmethod
    def strip_full_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Full name must be at least 2 characters.")
        return cleaned

    @field_validator("current_semester")
    @classmethod
    def clean_semester(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None
