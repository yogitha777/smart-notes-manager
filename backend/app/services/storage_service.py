from abc import ABC, abstractmethod
from functools import lru_cache
import logging
from pathlib import Path

from fastapi import Depends
from supabase import Client, create_client

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


class StorageError(Exception):
    """Raised when a private storage backend operation fails."""


class StorageObjectNotFoundError(StorageError):
    """Raised when a requested object does not exist in private storage."""


class StoragePayloadTooLargeError(StorageError):
    """Raised when an object exceeds the storage bucket or server size limit (HTTP 413)."""


def _is_payload_too_large_error(exc: Exception) -> bool:
    """Detect HTTP 413 / payload-too-large errors from Supabase Storage exceptions."""
    for attr in ("status_code", "status", "statusCode", "code"):
        val = getattr(exc, attr, None)
        if val in (413, "413"):
            return True

    to_dict = getattr(exc, "to_dict", None)
    if callable(to_dict):
        try:
            payload = to_dict()
            if isinstance(payload, dict) and payload.get("statusCode") in (413, "413"):
                return True
        except Exception:  # noqa: BLE001
            pass

    message = str(exc).lower()
    return (
        "payload too large" in message
        or "exceeded the maximum allowed size" in message
        or "statuscode: 413" in message
        or "status code 413" in message
        or "'statuscode': 413" in message
    )


class BaseStorageService(ABC):
    """Abstract interface for private object storage operations."""

    @abstractmethod
    def upload_bytes(self, storage_path: str, content: bytes, content_type: str) -> None:
        """Persist raw bytes at the given unique storage key."""

    @abstractmethod
    def download_bytes(self, storage_path: str) -> bytes:
        """Retrieve raw bytes from private storage."""

    @abstractmethod
    def delete_objects(self, storage_paths: list[str]) -> None:
        """Delete one or more objects from private storage. Raise StorageError on failure."""


class LocalPrivateStorageService(BaseStorageService):
    """
    Development/test private storage adapter storing objects in a local directory
    excluded from version control when Supabase credentials are not configured.
    """

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir.resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True)

    def _resolve_safe_path(self, storage_path: str) -> Path:
        clean_rel = storage_path.lstrip("/\\")
        target = (self.root_dir / clean_rel).resolve()
        if not target.is_relative_to(self.root_dir):
            raise StorageError("Invalid storage path.")
        return target

    def upload_bytes(self, storage_path: str, content: bytes, content_type: str) -> None:
        try:
            target = self._resolve_safe_path(storage_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        except StorageError:
            raise
        except OSError as exc:
            raise StorageError(f"Failed to store file locally: {exc}") from exc

    def download_bytes(self, storage_path: str) -> bytes:
        target = self._resolve_safe_path(storage_path)
        if not target.is_file():
            raise StorageObjectNotFoundError("Stored file not found.")
        try:
            return target.read_bytes()
        except OSError as exc:
            raise StorageError(f"Failed to read stored file: {exc}") from exc

    def delete_objects(self, storage_paths: list[str]) -> None:
        if not storage_paths:
            return
        errors: list[str] = []
        for path in storage_paths:
            try:
                target = self._resolve_safe_path(path)
                if target.exists():
                    target.unlink()
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{path}: {exc}")
        if errors:
            raise StorageError(
                "Failed to delete one or more stored objects: " + "; ".join(errors)
            )


class SupabaseStorageService(BaseStorageService):
    """Private Supabase Storage bucket backend using the server-side service-role key."""

    def __init__(self, url: str, service_role_key: str, bucket: str) -> None:
        self.bucket = bucket
        self._client: Client = create_client(url, service_role_key)

    def upload_bytes(self, storage_path: str, content: bytes, content_type: str) -> None:
        try:
            self._client.storage.from_(self.bucket).upload(
                path=storage_path,
                file=content,
                file_options={"content-type": content_type, "upsert": "false"},
            )
        except Exception as exc:  # noqa: BLE001
            if _is_payload_too_large_error(exc):
                logger.warning(
                    "Supabase upload rejected as payload too large (413) for %s: %s",
                    storage_path,
                    exc,
                )
                raise StoragePayloadTooLargeError(
                    "The generated file exceeds the private storage bucket size limit."
                ) from exc
            logger.error("Supabase upload failed for %s: %s", storage_path, exc)
            raise StorageError("Failed to upload file to private storage.") from exc

    def download_bytes(self, storage_path: str) -> bytes:
        try:
            data = self._client.storage.from_(self.bucket).download(storage_path)
            if data is None:
                raise StorageObjectNotFoundError("Stored file not found.")
            return data
        except StorageObjectNotFoundError:
            raise
        except Exception as exc:  # noqa: BLE001
            message = str(exc).lower()
            if "not found" in message or "404" in message:
                raise StorageObjectNotFoundError("Stored file not found.") from exc
            logger.error("Supabase download failed for %s: %s", storage_path, exc)
            raise StorageError("Failed to retrieve file from private storage.") from exc

    def delete_objects(self, storage_paths: list[str]) -> None:
        if not storage_paths:
            return
        try:
            self._client.storage.from_(self.bucket).remove(storage_paths)
        except Exception as exc:  # noqa: BLE001
            logger.error("Supabase delete failed for %s: %s", storage_paths, exc)
            raise StorageError(
                "Failed to remove file(s) from private storage."
            ) from exc


@lru_cache
def _cached_supabase_storage(
    url: str, key: str, bucket: str
) -> SupabaseStorageService:
    return SupabaseStorageService(url=url, service_role_key=key, bucket=bucket)


def get_storage_service(
    settings: Settings = Depends(get_settings),
) -> BaseStorageService:
    """Resolve configured private storage backend (Supabase or local dev adapter)."""
    if settings.SUPABASE_URL.strip() and settings.SUPABASE_SERVICE_ROLE_KEY.strip():
        return _cached_supabase_storage(
            settings.SUPABASE_URL.strip(),
            settings.SUPABASE_SERVICE_ROLE_KEY.strip(),
            settings.SUPABASE_STORAGE_BUCKET.strip(),
        )

    if settings.ENVIRONMENT.strip().lower() == "development":
        backend_root = Path(__file__).resolve().parents[2]
        return LocalPrivateStorageService(backend_root / settings.LOCAL_STORAGE_DIR)

    raise StorageError(
        "Supabase Storage credentials must be configured outside development."
    )
