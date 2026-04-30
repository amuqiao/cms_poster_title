import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.upload import Upload


class UploadRepo:
    @staticmethod
    async def create(
        db: AsyncSession,
        user_id: uuid.UUID,
        file_name: str,
        file_path: str,
        file_type: str,
        mime_type: str,
        file_size: int,
    ) -> Upload:
        upload = Upload(
            user_id=user_id,
            file_name=file_name,
            file_path=file_path,
            file_type=file_type,
            mime_type=mime_type,
            file_size=file_size,
        )
        db.add(upload)
        await db.flush()
        await db.refresh(upload)
        return upload

    @staticmethod
    async def get_by_id(db: AsyncSession, upload_id: uuid.UUID, user_id: uuid.UUID) -> Upload | None:
        result = await db.execute(
            select(Upload).where(Upload.id == upload_id, Upload.user_id == user_id)
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def get_by_id_any_user(db: AsyncSession, upload_id: uuid.UUID) -> Upload | None:
        result = await db.execute(select(Upload).where(Upload.id == upload_id))
        return result.scalar_one_or_none()
