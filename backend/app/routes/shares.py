from typing import Literal
import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.core.rate_limit import enforce_endpoint_rate_limits
from app.models.user import User
from app.schemas.auth import MessageResponse
from app.schemas.share import ShareCreateRequest, SharedWithMeItem, ShareSentResponse
from app.services import share_service

router = APIRouter(prefix="/api/shares", tags=["Sharing"])


@router.post("", response_model=ShareSentResponse, status_code=status.HTTP_201_CREATED)
def create_share(
    request: Request,
    payload: ShareCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ShareSentResponse:
    enforce_endpoint_rate_limits(
        request,
        db,
        settings,
        ip_scope="shares_create_ip",
        ip_limit=settings.RATE_LIMIT_SHARE_CREATE_IP_MAX,
        window_seconds=300,
        secondary_scope="shares_create_user",
        secondary_identifier=str(current_user.id),
        secondary_limit=settings.RATE_LIMIT_SHARE_CREATE_USER_MAX,
    )
    return share_service.create_share(db, current_user, payload)


@router.get("/sent", response_model=list[ShareSentResponse])
def list_sent_shares(
    resource_type: Literal["subject", "file", "pdf"] | None = Query(default=None),
    resource_id: uuid.UUID | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ShareSentResponse]:
    return share_service.list_sent_shares(
        db,
        current_user,
        resource_type=resource_type,
        resource_id=resource_id,
    )


@router.get("/received", response_model=list[SharedWithMeItem])
def list_received_shares(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[SharedWithMeItem]:
    return share_service.list_received_shares(db, current_user)


@router.delete("/{share_id}", response_model=MessageResponse)
def revoke_share(
    share_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MessageResponse:
    share_service.revoke_share(db, current_user, share_id)
    return MessageResponse(message="Sharing access revoked.")
