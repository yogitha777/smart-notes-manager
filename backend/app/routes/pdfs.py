from urllib.parse import quote
import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.user import User
from app.schemas.pdf import GeneratedPDFResponse
from app.services import pdf_service
from app.services.storage_service import BaseStorageService, get_storage_service

router = APIRouter(tags=["Generated PDFs"])


@router.get("/api/pdfs", response_model=list[GeneratedPDFResponse])
def list_my_pdfs(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[GeneratedPDFResponse]:
    return pdf_service.list_user_pdfs(db, current_user)


@router.post(
    "/api/subjects/{subject_id}/pdf/generate",
    response_model=GeneratedPDFResponse,
)
def generate_pdf_for_subject(
    subject_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: BaseStorageService = Depends(get_storage_service),
    settings: Settings = Depends(get_settings),
) -> GeneratedPDFResponse:
    return pdf_service.generate_subject_pdf(
        db=db,
        storage=storage,
        user=current_user,
        subject_id=subject_id,
        settings=settings,
    )


@router.get("/api/pdfs/{pdf_id}/content")
def stream_generated_pdf(
    pdf_id: uuid.UUID,
    download: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: BaseStorageService = Depends(get_storage_service),
) -> Response:
    pdf, content = pdf_service.get_readable_pdf_content(
        db=db,
        storage=storage,
        user=current_user,
        pdf_id=pdf_id,
    )
    disposition = "attachment" if download else "inline"
    encoded_name = quote(pdf.filename)
    headers = {
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{encoded_name}",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    }
    return Response(
        content=content,
        media_type="application/pdf",
        headers=headers,
    )
