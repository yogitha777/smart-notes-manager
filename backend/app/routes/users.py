from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.core.rate_limit import enforce_endpoint_rate_limits
from app.models.user import User
from app.schemas.user import UserResponse, UserSearchResult, UserUpdateRequest
from app.services import auth_service, user_service

router = APIRouter(prefix="/api/users", tags=["Users & Settings"])
_EMAIL_ADAPTER = TypeAdapter(EmailStr)


@router.get("/me", response_model=UserResponse)
def read_profile(current_user: User = Depends(get_current_user)) -> UserResponse:
    return UserResponse.model_validate(current_user)


@router.patch("/me", response_model=UserResponse)
def update_profile(
    payload: UserUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserResponse:
    updated = auth_service.update_user_profile(db, current_user, payload)
    return UserResponse.model_validate(updated)


@router.get("/search", response_model=list[UserSearchResult])
def search_users_by_email(
    request: Request,
    email: str = Query(..., min_length=3, max_length=255),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[UserSearchResult]:
    """Look up a single registered user by exact email address for sharing."""
    current_user_id = current_user.id
    enforce_endpoint_rate_limits(
        request,
        db,
        settings,
        ip_scope="users_search_ip",
        ip_limit=settings.RATE_LIMIT_USER_SEARCH_IP_MAX,
        window_seconds=300,
        secondary_scope="users_search_user",
        secondary_identifier=str(current_user_id),
        secondary_limit=settings.RATE_LIMIT_USER_SEARCH_USER_MAX,
    )

    candidate = email.strip()
    try:
        validated_email = str(_EMAIL_ADAPTER.validate_python(candidate)).lower()
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Please enter a complete, valid email address.",
        ) from exc

    matched_user = user_service.find_user_by_exact_email(
        db, current_user=current_user_id, email=validated_email
    )
    if matched_user is None:
        return []
    return [UserSearchResult.model_validate(matched_user)]
