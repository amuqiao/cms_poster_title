import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.image_gen import ImageGenJob, ImageGenResult
from app.models.task import Task


class ImageGenRepo:
    @staticmethod
    async def create_job(
        db: AsyncSession,
        task_id: uuid.UUID,
        prompt: str,
        model_id: str,
        mode: str,
        params: dict[str, Any],
        ref_image_upload_id: uuid.UUID | None = None,
    ) -> ImageGenJob:
        job = ImageGenJob(
            task_id=task_id,
            prompt=prompt,
            model_id=model_id,
            mode=mode,
            params=params,
            ref_image_upload_id=ref_image_upload_id,
        )
        db.add(job)
        await db.flush()
        return job

    @staticmethod
    async def get_job(db: AsyncSession, task_id: uuid.UUID) -> ImageGenJob | None:
        result = await db.execute(
            select(ImageGenJob).where(ImageGenJob.task_id == task_id)
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def add_result(
        db: AsyncSession,
        task_id: uuid.UUID,
        image_path: str,
        order_index: int,
    ) -> ImageGenResult:
        result = ImageGenResult(
            task_id=task_id,
            image_path=image_path,
            order_index=order_index,
        )
        db.add(result)
        await db.flush()
        await db.refresh(result)
        return result

    @staticmethod
    async def get_result(db: AsyncSession, result_id: uuid.UUID) -> ImageGenResult | None:
        result = await db.execute(
            select(ImageGenResult).where(ImageGenResult.id == result_id)
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def list_results(db: AsyncSession, task_id: uuid.UUID) -> list[ImageGenResult]:
        result = await db.execute(
            select(ImageGenResult)
            .where(ImageGenResult.task_id == task_id)
            .order_by(ImageGenResult.order_index.asc(), ImageGenResult.created_at.asc())
        )
        return list(result.scalars())

    @staticmethod
    async def list_tasks(
        db: AsyncSession,
        user_id: uuid.UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> list[tuple[Task, ImageGenJob, list[ImageGenResult]]]:
        task_rows = await db.execute(
            select(Task)
            .where(Task.user_id == user_id, Task.type == "image_gen")
            .order_by(Task.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        tasks = list(task_rows.scalars())

        result = []
        for task in tasks:
            job_row = await db.execute(
                select(ImageGenJob).where(ImageGenJob.task_id == task.id)
            )
            job = job_row.scalar_one_or_none()
            results_rows = await db.execute(
                select(ImageGenResult)
                .where(ImageGenResult.task_id == task.id)
                .order_by(ImageGenResult.order_index.asc())
            )
            results = list(results_rows.scalars())
            result.append((task, job, results))
        return result

    @staticmethod
    async def count_tasks(db: AsyncSession, user_id: uuid.UUID) -> int:
        row = await db.execute(
            select(func.count()).select_from(Task).where(
                Task.user_id == user_id, Task.type == "image_gen"
            )
        )
        return row.scalar_one()
