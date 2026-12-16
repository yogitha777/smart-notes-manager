from urllib.parse import quote
import uuid

from fastapi import (
    APIRouter,
    Depends,
    File,
    Query,
    Response,
    UploadFile,
    status,
)
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.user import User
from app.schemas.auth import MessageResponse
from app.schemas.file import BatchUploadResponse, SubjectFilesListResponse
from app.services import file_service
from app.services.storage_service import BaseStorageService, get_storage_service

router = APIRouter(tags=["Files"])


@router.get(
    "/api/subjects/{subject_id}/files",
    response_model=SubjectFilesListResponse,
)
def list_subject_files(
    subject_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SubjectFilesListResponse:
    return file_service.list_subject_files(db, current_user, subject_id)


@router.post(
    "/api/subjects/{subject_id}/files",
    response_model=BatchUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
def upload_subject_files(
    subject_id: uuid.UUID,
    files: list[UploadFile] = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: BaseStorageService = Depends(get_storage_service),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    batch_result = file_service.upload_files_to_subject(
        db=db,
        storage=storage,
        settings=settings,
        user=current_user,
        subject_id=subject_id,
        uploads=files,
    )

    if batch_result.succeeded_count == 0:
        if any(
            item.error and "combined upload batch exceeds" in item.error.lower()
            for item in batch_result.results
        ):
            status_code = status.HTTP_413_CONTENT_TOO_LARGE
        else:
            status_code = status.HTTP_400_BAD_REQUEST
    elif batch_result.failed_count > 0:
        status_code = status.HTTP_207_MULTI_STATUS
    else:
        status_code = status.HTTP_201_CREATED

    return JSONResponse(
        status_code=status_code,
        content=jsonable_encoder(batch_result),
    )


@router.get("/api/files/{file_id}/content")
def stream_file_content(
    file_id: uuid.UUID,
    download: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: BaseStorageService = Depends(get_storage_service),
) -> Response:
    uploaded, content = file_service.get_readable_file_content(
        db=db,
        storage=storage,
        user=current_user,
        file_id=file_id,
    )
    disposition = "attachment" if download else "inline"
    encoded_name = quote(uploaded.original_filename)
    headers = {
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{encoded_name}",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    }
    return Response(
        content=content,
        media_type=uploaded.mime_type,
        headers=headers,
    )


@router.delete("/api/files/{file_id}", response_model=MessageResponse)
def delete_file(
    file_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: BaseStorageService = Depends(get_storage_service),
) -> MessageResponse:
    file_service.delete_uploaded_file(
        db=db,
        storage=storage,
        user=current_user,
        file_id=file_id,
    )
    return MessageResponse(message="File deleted successfully.")
