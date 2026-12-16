import hashlib
import ipaddress
import logging
import secrets
import time

from fastapi import HTTPException, Request, status
from sqlalchemy import case, delete
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.rate_limit import RateLimitBucket

logger = logging.getLogger(__name__)


def _parse_ip(raw_ip: str) -> str | None:
    candidate = raw_ip.strip()
    if not candidate:
        return None
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def get_client_ip(request: Request, settings: Settings) -> str:
    """
    Resolve client IP address safely.

    When TRUST_PROXY_HEADERS is False, forwarding headers are ignored completely.
    When TRUST_PROXY_HEADERS is True (behind trusted reverse proxies that append
    the connecting peer IP to X-Forwarded-For), select from the right side of the
    chain using TRUSTED_PROXY_COUNT so client-prepended entries cannot spoof limits.
    """
    if settings.TRUST_PROXY_HEADERS:
        forwarded_for = request.headers.get("x-forwarded-for", "")
        if forwarded_for:
            valid_ips = [
                parsed
                for part in forwarded_for.split(",")
                if (parsed := _parse_ip(part)) is not None
            ]
            if len(valid_ips) >= settings.TRUSTED_PROXY_COUNT:
                return valid_ips[-settings.TRUSTED_PROXY_COUNT]
            if valid_ips:
                return valid_ips[0]

        real_ip = _parse_ip(request.headers.get("x-real-ip", ""))
        if real_ip:
            return real_ip

    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _build_bucket_key(scope: str, identifier: str) -> str:
    digest = hashlib.sha256(identifier.encode("utf-8")).hexdigest()[:32]
    return f"{scope}:{digest}"


def enforce_rate_limit(
    db: Session,
    *,
    scope: str,
    identifier: str,
    max_requests: int,
    window_seconds: int,
) -> None:
    """
    Atomically increment a shared DB-backed rate-limit bucket on the existing
    request-scoped SQLAlchemy session and commit immediately so failed auth
    attempts persist without opening a second concurrent connection.

    Fails closed (HTTP 503) on SQLAlchemy errors (e.g., if `rate_limit_buckets`
    is missing because Alembic migrations were not run before startup, or if the
    database is unavailable).
    """
    if max_requests <= 0:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please try again later.",
            headers={"Retry-After": str(max(1, window_seconds))},
        )

    if db.new or db.dirty or db.deleted:
        raise RuntimeError(
            "enforce_rate_limit must be called before mutating ORM objects in the request session."
        )

    bind = db.get_bind()
    insert_fn = pg_insert if bind.dialect.name == "postgresql" else sqlite_insert

    now_ts = int(time.time())
    new_expires_ts = now_ts + window_seconds
    bucket_key = _build_bucket_key(scope, identifier)

    stmt = (
        insert_fn(RateLimitBucket)
        .values(
            bucket_key=bucket_key,
            window_start_epoch=now_ts,
            request_count=1,
            expires_at_epoch=new_expires_ts,
        )
        .on_conflict_do_update(
            index_elements=[RateLimitBucket.bucket_key],
            set_={
                "request_count": case(
                    (RateLimitBucket.expires_at_epoch <= now_ts, 1),
                    else_=RateLimitBucket.request_count + 1,
                ),
                "window_start_epoch": case(
                    (RateLimitBucket.expires_at_epoch <= now_ts, now_ts),
                    else_=RateLimitBucket.window_start_epoch,
                ),
                "expires_at_epoch": case(
                    (RateLimitBucket.expires_at_epoch <= now_ts, new_expires_ts),
                    else_=RateLimitBucket.expires_at_epoch,
                ),
            },
        )
        .returning(RateLimitBucket.request_count, RateLimitBucket.expires_at_epoch)
    )

    try:
        row = db.execute(stmt).one()
        if secrets.randbelow(100) == 0:
            db.execute(
                delete(RateLimitBucket).where(
                    RateLimitBucket.expires_at_epoch < now_ts - 3600
                )
            )
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception(
            "Rate-limiter database failure for scope '%s' (ensure Alembic migrations "
            "including 'rate_limit_buckets' are applied before starting the backend).",
            scope,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Service temporarily unavailable. Please try again later.",
        ) from exc

    request_count, expires_at_epoch = int(row[0]), int(row[1])
    if request_count > max_requests:
        retry_after = max(1, expires_at_epoch - now_ts)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )


def enforce_endpoint_rate_limits(
    request: Request,
    db: Session,
    settings: Settings,
    *,
    ip_scope: str,
    ip_limit: int,
    window_seconds: int,
    secondary_scope: str | None = None,
    secondary_identifier: str | None = None,
    secondary_limit: int | None = None,
) -> None:
    """Apply both IP-based and optional account/user-based limits uniformly."""
    if not settings.RATE_LIMIT_ENABLED:
        return

    client_ip = get_client_ip(request, settings)
    enforce_rate_limit(
        db,
        scope=ip_scope,
        identifier=client_ip,
        max_requests=ip_limit,
        window_seconds=window_seconds,
    )

    if secondary_scope and secondary_identifier and secondary_limit is not None:
        enforce_rate_limit(
            db,
            scope=secondary_scope,
            identifier=secondary_identifier,
            max_requests=secondary_limit,
            window_seconds=window_seconds,
        )
