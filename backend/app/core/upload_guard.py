import re

from fastapi import FastAPI, status
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import Settings, get_settings

_UPLOAD_PATH_RE = re.compile(r"^/api/subjects/[^/]+/files/?$")
_MULTIPART_OVERHEAD_BYTES = 1024 * 1024  # 1 MiB allowance for multipart headers/boundaries


class PayloadTooLargeError(Exception):
    """Raised when a streaming/chunked upload exceeds the combined batch body limit."""

    def __init__(self, max_batch_mb: int) -> None:
        self.max_batch_mb = max_batch_mb
        super().__init__(
            f"Upload request exceeds the {max_batch_mb} MB combined batch size limit."
        )


def _too_large_response(max_batch_mb: int) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
        content={
            "detail": (
                f"Upload request exceeds the {max_batch_mb} MB "
                "combined batch size limit."
            )
        },
    )


class UploadBodyLimitMiddleware:
    """
    ASGI middleware that enforces combined batch upload body limits before
    Starlette's multipart parser spools incoming parts to temporary storage.
    Handles both Content-Length and chunked transfer-encoded requests.
    """

    def __init__(self, app: ASGIApp, fastapi_app: FastAPI) -> None:
        self.app = app
        self.fastapi_app = fastapi_app

    def _get_effective_settings(self) -> Settings:
        override = self.fastapi_app.dependency_overrides.get(get_settings)
        if override is not None:
            return override()
        return get_settings()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope.get("method") != "POST"
            or not _UPLOAD_PATH_RE.match(scope.get("path", ""))
        ):
            await self.app(scope, receive, send)
            return

        settings = self._get_effective_settings()
        max_batch_bytes = settings.MAX_BATCH_UPLOAD_SIZE_MB * 1024 * 1024
        if max_batch_bytes <= 0:
            await self.app(scope, receive, send)
            return

        max_body_bytes = max_batch_bytes + _MULTIPART_OVERHEAD_BYTES

        raw_content_length: bytes | None = None
        for header_name, header_val in scope.get("headers", ()):
            if header_name.lower() == b"content-length":
                raw_content_length = header_val
                break

        if raw_content_length is not None:
            try:
                content_length = int(raw_content_length.decode("ascii"))
            except (UnicodeDecodeError, ValueError):
                content_length = -1
            if content_length < 0:
                response = JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content={"detail": "Invalid Content-Length header."},
                )
                await response(scope, receive, send)
                return
            if content_length > max_body_bytes:
                response = _too_large_response(settings.MAX_BATCH_UPLOAD_SIZE_MB)
                await response(scope, receive, send)
                return

        total_received = 0
        limit_exceeded = False

        async def limited_receive() -> Message:
            nonlocal total_received, limit_exceeded
            message = await receive()
            if message["type"] == "http.request":
                body_chunk = message.get("body", b"")
                total_received += len(body_chunk)
                if total_received > max_body_bytes:
                    limit_exceeded = True
                    raise PayloadTooLargeError(settings.MAX_BATCH_UPLOAD_SIZE_MB)
            return message

        async def guarded_send(message: Message) -> None:
            # Suppress FastAPI's generic 400 body-parse error if our streaming guard
            # aborted the multipart read due to exceeding max_body_bytes.
            if limit_exceeded:
                return
            await send(message)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except PayloadTooLargeError:
            limit_exceeded = True

        if limit_exceeded:
            response = _too_large_response(settings.MAX_BATCH_UPLOAD_SIZE_MB)
            await response(scope, receive, send)
