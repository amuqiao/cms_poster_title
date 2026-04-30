import uuid
from pathlib import Path

from app.core.config import settings


class StorageService:
    @staticmethod
    def save_upload(data: bytes, original_ext: str) -> tuple[str, str]:
        """Save upload file. Returns (relative_path, full_path)."""
        fname = f"{uuid.uuid4()}{original_ext}"
        rel = f"uploads/{fname}"
        full = settings.storage_path / rel
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_bytes(data)
        return rel, str(full)

    @staticmethod
    def save_output(data: bytes, suffix: str, ext: str) -> tuple[str, str]:
        """Save generated output. Returns (relative_path, full_path)."""
        fname = f"{uuid.uuid4()}_{suffix}{ext}"
        rel = f"outputs/{fname}"
        full = settings.storage_path / rel
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_bytes(data)
        return rel, str(full)

    @staticmethod
    def read(relative_path: str) -> bytes:
        return (settings.storage_path / relative_path).read_bytes()

    @staticmethod
    def full_path(relative_path: str) -> Path:
        return settings.storage_path / relative_path

    @staticmethod
    def exists(relative_path: str) -> bool:
        return (settings.storage_path / relative_path).exists()


storage = StorageService()
