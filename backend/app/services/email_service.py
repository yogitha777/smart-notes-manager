from email.message import EmailMessage
import logging
import smtplib

from app.core.config import Settings

logger = logging.getLogger(__name__)


def send_password_reset_email(
    recipient_email: str, reset_url: str, settings: Settings
) -> bool:
    """
    Send a password reset link via SMTP if configured.
    Returns True if an email was sent via SMTP, False if logged in local dev mode.
    """
    if not settings.SMTP_HOST.strip():
        if settings.DEBUG and settings.ENVIRONMENT.strip().lower() == "development":
            logger.info(
                "Password reset link generated for %s (SMTP not configured): %s",
                recipient_email,
                reset_url,
            )
        else:
            logger.warning(
                "SMTP_HOST is not configured; password reset email skipped for %s.",
                recipient_email,
            )
        return False

    message = EmailMessage()
    message["Subject"] = f"{settings.APP_NAME} - Password Reset Request"
    message["From"] = settings.SMTP_FROM_EMAIL
    message["To"] = recipient_email
    message.set_content(
        f"You requested a password reset for {settings.APP_NAME}.\n\n"
        f"Reset your password using the link below (valid for "
        f"{settings.PASSWORD_RESET_TOKEN_EXPIRE_MINUTES} minutes):\n\n"
        f"{reset_url}\n\n"
        f"If you did not request this, you can safely ignore this email."
    )

    with smtplib.SMTP(
        settings.SMTP_HOST,
        settings.SMTP_PORT,
        timeout=settings.SMTP_TIMEOUT_SECONDS,
    ) as server:
        if settings.SMTP_USE_TLS:
            server.starttls()
        if settings.SMTP_USER and settings.SMTP_PASSWORD:
            server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
        server.send_message(message)

    return True


def send_password_reset_email_safe(
    recipient_email: str, reset_url: str, settings: Settings
) -> bool:
    """
    Send a password reset email via SMTP without letting SMTP outages crash or
    reveal account existence in background/request handlers. Never logs tokens.
    """
    try:
        return send_password_reset_email(recipient_email, reset_url, settings)
    except Exception:
        logger.exception(
            "Failed to send password reset email via SMTP host '%s'.",
            settings.SMTP_HOST,
        )
        return False
