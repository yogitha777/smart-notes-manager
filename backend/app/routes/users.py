from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.user import User
from app.schemas.user import UserResponse, UserSearchResult, UserUpdateRequest
from app.services import auth_service

router = APIRouter(prefix="/api/users", tags=["Users & Settings"])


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
    email: str = Query(..., min_length=3, max_length=255),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[UserSearchResult]:
    """Search registered users by email substring for sharing (excludes self)."""
    query = email.strip().lower()
    if len(query) < 3:
        return []

    users = list(
        db.scalars(
            select(User)
            .where(
                User.id != current_user.id,
                User.email.ilike(f"%{query}%"),
            )
            .order_by(User.email.asc())
            .limit(8)
        ).all()
    )
    return [UserSearchResult.model_validate(u) for u in users]
