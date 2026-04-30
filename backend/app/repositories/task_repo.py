import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.task import Task


class TaskRepo:
    @staticmethod
    async def create(
        db: AsyncSession,
        user_id: uuid.UUID,
        batch_id: uuid.UUID,
        task_type: str = "title_gen",
    ) -> Task:
        task = Task(user_id=user_id, batch_id=batch_id, type=task_type)
        db.add(task)
        await db.flush()
        return task

    @staticmethod
    async def get_by_id(db: AsyncSession, task_id: uuid.UUID, user_id: uuid.UUID) -> Task | None:
        result = await db.execute(
            select(Task)
            .where(Task.id == task_id, Task.user_id == user_id)
            .options(selectinload(Task.title_gen_job))
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def get_by_id_any(db: AsyncSession, task_id: uuid.UUID) -> Task | None:
        result = await db.execute(select(Task).where(Task.id == task_id))
        return result.scalar_one_or_none()

    @staticmethod
    async def update_status(
        db: AsyncSession,
        task_id: uuid.UUID,
        status: str,
        celery_task_id: str | None = None,
        error_message: str | None = None,
    ) -> None:
        result = await db.execute(select(Task).where(Task.id == task_id))
        task = result.scalar_one_or_none()
        if task:
            task.status = status
            task.updated_at = datetime.now(timezone.utc)
            if celery_task_id is not None:
                task.celery_task_id = celery_task_id
            if error_message is not None:
                task.error_message = error_message
            await db.flush()

    @staticmethod
    async def count_by_user(db: AsyncSession, user_id: uuid.UUID) -> int:
        result = await db.execute(
            select(func.count()).select_from(Task).where(Task.user_id == user_id)
        )
        return result.scalar_one()

    @staticmethod
    async def count_batches(db: AsyncSession, user_id: uuid.UUID) -> int:
        result = await db.execute(
            select(func.count(Task.batch_id.distinct()))
            .where(Task.user_id == user_id, Task.type == "title_gen")
        )
        return result.scalar_one()

    @staticmethod
    async def list_by_user(db: AsyncSession, user_id: uuid.UUID, limit: int = 50, offset: int = 0) -> list[Task]:
        result = await db.execute(
            select(Task)
            .where(Task.user_id == user_id)
            .order_by(Task.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars())

    @staticmethod
    async def list_by_batch(db: AsyncSession, batch_id: uuid.UUID, user_id: uuid.UUID) -> list[Task]:
        result = await db.execute(
            select(Task)
            .where(Task.batch_id == batch_id, Task.user_id == user_id)
            .order_by(Task.created_at.asc())
            .options(selectinload(Task.title_gen_job))
        )
        return list(result.scalars())

    @staticmethod
    async def list_batches(db: AsyncSession, user_id: uuid.UUID, limit: int = 20, offset: int = 0) -> list[dict]:
        result = await db.execute(
            select(Task)
            .where(Task.user_id == user_id, Task.type == "title_gen")
            .order_by(Task.created_at.desc())
            .limit(limit * 20)  # fetch more to aggregate
            .offset(offset)
        )
        tasks = list(result.scalars())
        batches: dict[uuid.UUID, dict] = {}
        for t in tasks:
            bid = t.batch_id
            if bid not in batches:
                batches[bid] = {
                    "batch_id": str(bid),
                    "created_at": t.created_at,
                    "language_count": 0,
                    "done_count": 0,
                    "failed_count": 0,
                    "has_running": False,
                    "status": "pending",
                }
            batches[bid]["language_count"] += 1
            if t.status == "done":
                batches[bid]["done_count"] += 1
            elif t.status == "failed":
                batches[bid]["failed_count"] = batches[bid].get("failed_count", 0) + 1
            elif t.status in ("pending", "running"):
                batches[bid]["has_running"] = True
        # derive batch status
        for b in batches.values():
            lc = b["language_count"]
            dc = b["done_count"]
            fc = b.get("failed_count", 0)
            if dc == lc:
                b["status"] = "done"
            elif dc > 0 or (fc > 0 and dc + fc == lc):
                b["status"] = "partial_failed"
            elif fc == lc:
                b["status"] = "failed"
            elif b.get("has_running"):
                b["status"] = "running"
            else:
                b["status"] = "pending"
        return list(batches.values())[:limit]
