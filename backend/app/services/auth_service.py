from datetime import datetime, timedelta, timezone

from fastapi import BackgroundTasks, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import (
    create_access_token,
    generate_reset_token,
    hash_password,
    hash_token,
    needs_password_rehash,
    verify_password,
)
from app.models.user import PasswordResetToken, User
from app.schemas.auth import RegisterRequest
from app.schemas.user import UserUpdateRequest
from app.services.email_service import (
    send_password_reset_email,
    send_password_reset_email_safe,
)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def register_user(db: Session, payload: RegisterRequest) -> User:
    """Create a new user account with an Argon2-hashed password."""
    existing = db.scalar(select(User).where(User.email == payload.email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email address already exists.",
        )

    user = User(
        full_name=payload.full_name,
        email=payload.email,
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email address already exists.",
        ) from exc
    db.refresh(user)
    return user


def authenticate_user(db: Session, email: str, password: str) -> tuple[User, str]:
    """Validate credentials and return the authenticated User and JWT access token."""
    user = db.scalar(select(User).where(User.email == email))
    if user is None or not verify_password(password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if needs_password_rehash(user.password_hash):
        user.password_hash = hash_password(password)
        db.commit()
        db.refresh(user)

    token = create_access_token(
        user_id=user.id,
        email=user.email,
        token_version=user.token_version,
    )
    return user, token


def logout_user(db: Session, user: User) -> None:
    """Invalidate active JWTs for this user by incrementing token_version."""
    user.token_version += 1
    db.commit()


def initiate_password_reset(
    db: Session,
    email: str,
    settings: Settings,
    background_tasks: BackgroundTasks | None = None,
) -> str | None:
    """
    Create a single-use, time-limited password reset token if the email exists.
    Schedules SMTP delivery in the background when configured and catches SMTP errors
    safely without revealing account existence.
    Returns a development reset link only when DEBUG=true, ENVIRONMENT=development,
    and SMTP is not configured.
    """
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        return None

    now = datetime.now(timezone.utc)
    # Invalidate prior unused reset tokens for this user
    db.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.used_at.is_(None),
        )
        .values(used_at=now)
    )

    raw_token = generate_reset_token()
    reset_record = PasswordResetToken(
        user_id=user.id,
        token_hash=hash_token(raw_token),
        expires_at=now + timedelta(minutes=settings.PASSWORD_RESET_TOKEN_EXPIRE_MINUTES),
    )
    db.add(reset_record)
    db.commit()

    base_origin = settings.FRONTEND_ORIGIN.split(",")[0].strip().rstrip("/")
    reset_url = f"{base_origin}/reset-password?token={raw_token}"

    if settings.SMTP_HOST.strip():
        if background_tasks is not None:
            background_tasks.add_task(
                send_password_reset_email_safe,
                user.email,
                reset_url,
                settings,
            )
        else:
            send_password_reset_email_safe(user.email, reset_url, settings)
        return None

    sent_via_smtp = send_password_reset_email(user.email, reset_url, settings)
    if (
        not sent_via_smtp
        and settings.DEBUG
        and settings.ENVIRONMENT.strip().lower() == "development"
    ):
        return reset_url
    return None


def reset_password_with_token(db: Session, raw_token: str, new_password: str) -> None:
    """Consume a valid, unexpired, unused reset token and update the user's password."""
    token_digest = hash_token(raw_token)
    reset_record = db.scalar(
        select(PasswordResetToken).where(
            PasswordResetToken.token_hash == token_digest
        )
    )

    now = datetime.now(timezone.utc)
    if (
        reset_record is None
        or reset_record.used_at is not None
        or _ensure_utc(reset_record.expires_at) <= now
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token.",
        )

    user = db.get(User, reset_record.user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token.",
        )

    reset_record.used_at = now
    user.password_hash = hash_password(new_password)
    user.token_version += 1
    db.commit()


def change_user_password(
    db: Session, user: User, current_password: str, new_password: str
) -> str:
    """Verify current password, update Argon2 hash, and return a fresh JWT."""
    if not verify_password(current_password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )

    user.password_hash = hash_password(new_password)
    user.token_version += 1
    db.commit()
    db.refresh(user)

    return create_access_token(
        user_id=user.id,
        email=user.email,
        token_version=user.token_version,
    )


def update_user_profile(db: Session, user: User, payload: UserUpdateRequest) -> User:
    """Update editable profile settings for the authenticated user."""
    fields_set = payload.model_fields_set
    if "full_name" in fields_set and payload.full_name is not None:
        user.full_name = payload.full_name
    if "current_semester" in fields_set:
        user.current_semester = payload.current_semester

    db.commit()
    db.refresh(user)
    return user
