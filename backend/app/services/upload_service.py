import uuid
from pathlib import Path

import filetype
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.storage import storage
from app.models.upload import Upload
from app.models.user import User
from app.repositories.upload_repo import UploadRepo

ALLOWED_MIMES = {"image/png", "image/jpeg", "image/webp"}
MAX_SIZE = 20 * 1024 * 1024  # 20MB
ALLOWED_FILE_TYPES = {"reference_style", "poster_base"}


from app.core.exceptions import AppError


class UploadError(AppError):
    pass


class UploadService:
    @staticmethod
    async def upload(
        db: AsyncSession,
        user: User,
        file_data: bytes,
        original_filename: str,
        file_type: str,
    ) -> Upload:
        if file_type not in ALLOWED_FILE_TYPES:
            raise UploadError("UPLOAD_INVALID_FILE_TYPE_PARAM", f"file_type must be one of {ALLOWED_FILE_TYPES}")

        if len(file_data) > MAX_SIZE:
            raise UploadError("UPLOAD_SIZE_EXCEEDED", "File exceeds 20MB limit", 413)

        kind = filetype.guess(file_data)
        if not kind or kind.mime not in ALLOWED_MIMES:
            raise UploadError("UPLOAD_INVALID_TYPE", "Only PNG, JPEG, WEBP files are allowed")

        ext_map = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}
        ext = ext_map.get(kind.mime, ".bin")

        orig_ext = Path(original_filename).suffix.lower()
        if orig_ext and orig_ext != ext.replace(".jpg", ".jpeg") and not (orig_ext in (".jpg", ".jpeg") and ext == ".jpg"):
            pass  # allow minor mismatches; filetype is authoritative

        rel_path, _ = storage.save_upload(file_data, ext)

        upload = await UploadRepo.create(
            db,
            user_id=user.id,
            file_name=original_filename,
            file_path=rel_path,
            file_type=file_type,
            mime_type=kind.mime,
            file_size=len(file_data),
        )
        await db.commit()
        return upload
