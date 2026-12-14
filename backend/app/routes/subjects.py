from typing import Literal
import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.user import User
from app.schemas.auth import MessageResponse
from app.schemas.subject import (
    SubjectCreateRequest,
    SubjectDetailResponse,
    SubjectResponse,
    SubjectUpdateRequest,
)
from app.services import subject_service
from app.services.storage_service import BaseStorageService, get_storage_service

router = APIRouter(prefix="/api/subjects", tags=["Subjects"])


@router.get("", response_model=list[SubjectResponse])
def list_my_subjects(
    sort: Literal["recent", "alphabetical"] = Query(default="recent"),
    search: str | None = Query(default=None, max_length=120),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[SubjectResponse]:
    return subject_service.list_subjects(
        db, current_user, sort_by=sort, search=search
    )


@router.post("", response_model=SubjectResponse, status_code=status.HTTP_201_CREATED)
def create_my_subject(
    payload: SubjectCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SubjectResponse:
    return subject_service.create_subject(db, current_user, payload)


@router.get("/{subject_id}", response_model=SubjectDetailResponse)
def get_my_subject_detail(
    subject_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SubjectDetailResponse:
    return subject_service.get_subject_detail(db, current_user, subject_id)


@router.patch("/{subject_id}", response_model=SubjectResponse)
def update_my_subject(
    subject_id: uuid.UUID,
    payload: SubjectUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SubjectResponse:
    return subject_service.update_subject(db, current_user, subject_id, payload)


@router.delete("/{subject_id}", response_model=MessageResponse)
def delete_my_subject(
    subject_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: BaseStorageService = Depends(get_storage_service),
) -> MessageResponse:
    subject_service.delete_subject(db, storage, current_user, subject_id)
    return MessageResponse(message="Subject deleted successfully.")
