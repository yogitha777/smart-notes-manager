from fastapi import APIRouter, BackgroundTasks, Depends, Request, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.core.rate_limit import enforce_endpoint_rate_limits
from app.core.security import hash_token
from app.models.user import User
from app.schemas.auth import (
    AuthTokenResponse,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    LoginRequest,
    MessageResponse,
    RegisterRequest,
    RegisterResponse,
    ResetPasswordRequest,
)
from app.schemas.user import UserResponse
from app.services import auth_service

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


@router.post(
    "/register",
    response_model=RegisterResponse,
    status_code=status.HTTP_201_CREATED,
)
def register(
    request: Request,
    payload: RegisterRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> RegisterResponse:
    enforce_endpoint_rate_limits(
        request,
        db,
        settings,
        ip_scope="auth_register_ip",
        ip_limit=settings.RATE_LIMIT_REGISTER_IP_MAX,
        window_seconds=900,
        secondary_scope="auth_register_acct",
        secondary_identifier=payload.email,
        secondary_limit=settings.RATE_LIMIT_REGISTER_ACCOUNT_MAX,
    )
    user = auth_service.register_user(db, payload)
    return RegisterResponse(
        message="Account created successfully. Please log in.",
        user=UserResponse.model_validate(user),
    )


@router.post("/login", response_model=AuthTokenResponse)
def login(
    request: Request,
    payload: LoginRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthTokenResponse:
    enforce_endpoint_rate_limits(
        request,
        db,
        settings,
        ip_scope="auth_login_ip",
        ip_limit=settings.RATE_LIMIT_LOGIN_IP_MAX,
        window_seconds=300,
        secondary_scope="auth_login_acct",
        secondary_identifier=payload.email,
        secondary_limit=settings.RATE_LIMIT_LOGIN_ACCOUNT_MAX,
    )
    user, access_token = auth_service.authenticate_user(
        db, payload.email, payload.password
    )
    return AuthTokenResponse(
        access_token=access_token,
        user=UserResponse.model_validate(user),
    )


@router.post("/logout", response_model=MessageResponse)
def logout(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MessageResponse:
    auth_service.logout_user(db, current_user)
    return MessageResponse(message="Logged out successfully.")


@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)) -> UserResponse:
    return UserResponse.model_validate(current_user)


@router.post("/forgot-password", response_model=ForgotPasswordResponse)
def forgot_password(
    request: Request,
    payload: ForgotPasswordRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ForgotPasswordResponse:
    enforce_endpoint_rate_limits(
        request,
        db,
        settings,
        ip_scope="auth_forgot_ip",
        ip_limit=settings.RATE_LIMIT_FORGOT_PASSWORD_IP_MAX,
        window_seconds=900,
        secondary_scope="auth_forgot_acct",
        secondary_identifier=payload.email,
        secondary_limit=settings.RATE_LIMIT_FORGOT_PASSWORD_ACCOUNT_MAX,
    )
    dev_link = auth_service.initiate_password_reset(
        db, payload.email, settings, background_tasks=background_tasks
    )
    return ForgotPasswordResponse(
        message="If an account with that email exists, a password reset link has been sent.",
        dev_reset_link=dev_link,
    )


@router.post("/reset-password", response_model=MessageResponse)
def reset_password(
    request: Request,
    payload: ResetPasswordRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    enforce_endpoint_rate_limits(
        request,
        db,
        settings,
        ip_scope="auth_reset_ip",
        ip_limit=settings.RATE_LIMIT_RESET_PASSWORD_IP_MAX,
        window_seconds=900,
        secondary_scope="auth_reset_token",
        secondary_identifier=hash_token(payload.token)[:16],
        secondary_limit=settings.RATE_LIMIT_RESET_PASSWORD_TOKEN_MAX,
    )
    auth_service.reset_password_with_token(db, payload.token, payload.new_password)
    return MessageResponse(
        message="Password has been reset successfully. You may now log in."
    )


@router.post("/change-password", response_model=AuthTokenResponse)
def change_password(
    request: Request,
    payload: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthTokenResponse:
    enforce_endpoint_rate_limits(
        request,
        db,
        settings,
        ip_scope="auth_change_pw_ip",
        ip_limit=settings.RATE_LIMIT_CHANGE_PASSWORD_IP_MAX,
        window_seconds=900,
        secondary_scope="auth_change_pw_user",
        secondary_identifier=str(current_user.id),
        secondary_limit=settings.RATE_LIMIT_CHANGE_PASSWORD_USER_MAX,
    )
    new_token = auth_service.change_user_password(
        db, current_user, payload.current_password, payload.new_password
    )
    return AuthTokenResponse(
        access_token=new_token,
        user=UserResponse.model_validate(current_user),
    )
