import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.title_gen import TitleGenJob, TitleGenResult


class TitleGenRepo:
    @staticmethod
    async def create_job(
        db: AsyncSession,
        task_id: uuid.UUID,
        style_upload_id: uuid.UUID,
        poster_upload_id: uuid.UUID | None,
        target_text: str,
        language: str,
        extra_prompt: str = "",
        highlighted_words: str = "",
        model: str = "dall-e-3",
        batch_size: int = 1,
        title_width_ratio: float = 0.88,
        title_bottom_offset_ratio: float = 0.10,
    ) -> TitleGenJob:
        job = TitleGenJob(
            task_id=task_id,
            style_upload_id=style_upload_id,
            poster_upload_id=poster_upload_id,
            target_text=target_text,
            language=language,
            extra_prompt=extra_prompt,
            highlighted_words=highlighted_words,
            model=model,
            batch_size=batch_size,
            title_width_ratio=title_width_ratio,
            title_bottom_offset_ratio=title_bottom_offset_ratio,
        )
        db.add(job)
        await db.flush()
        return job

    @staticmethod
    async def get_job(db: AsyncSession, task_id: uuid.UUID) -> TitleGenJob | None:
        result = await db.execute(
            select(TitleGenJob)
            .where(TitleGenJob.task_id == task_id)
            .options(selectinload(TitleGenJob.results))
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def update_assembled_prompt(db: AsyncSession, task_id: uuid.UUID, prompt: str) -> None:
        result = await db.execute(select(TitleGenJob).where(TitleGenJob.task_id == task_id))
        job = result.scalar_one_or_none()
        if job:
            job.assembled_prompt = prompt
            await db.flush()

    @staticmethod
    async def add_result(
        db: AsyncSession,
        task_id: uuid.UUID,
        result_type: str,
        image_path: str,
        order_index: int = 0,
    ) -> TitleGenResult:
        result = TitleGenResult(
            task_id=task_id,
            result_type=result_type,
            image_path=image_path,
            order_index=order_index,
        )
        db.add(result)
        await db.flush()
        await db.refresh(result)
        return result

    @staticmethod
    async def get_result(db: AsyncSession, result_id: uuid.UUID) -> TitleGenResult | None:
        result = await db.execute(select(TitleGenResult).where(TitleGenResult.id == result_id))
        return result.scalar_one_or_none()

    @staticmethod
    async def list_results(db: AsyncSession, task_id: uuid.UUID) -> list[TitleGenResult]:
        result = await db.execute(
            select(TitleGenResult)
            .where(TitleGenResult.task_id == task_id)
            .order_by(TitleGenResult.order_index.asc(), TitleGenResult.created_at.asc())
        )
        return list(result.scalars())
