import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.user import User


def find_user_by_exact_email(
    db: Session, *, current_user: User | uuid.UUID, email: str
) -> User | None:
    """
    Look up a single registered user by exact normalized email (excluding self).
    Never performs partial or substring matching.
    """
    normalized = email.strip().lower()
    if not normalized:
        return None

    exclude_user_id = (
        current_user if isinstance(current_user, uuid.UUID) else current_user.id
    )

    return db.scalar(
        select(User).where(
            User.id != exclude_user_id,
            func.lower(User.email) == normalized,
        )
    )
