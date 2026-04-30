import asyncio
import uuid

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.task_repo import TaskRepo
from app.repositories.title_gen_repo import TitleGenRepo


class TaskService:
    @staticmethod
    async def list_tasks(
        db: AsyncSession, user_id: uuid.UUID, limit: int = 20, offset: int = 0
    ) -> tuple[list[dict], int]:
        tasks, total = await asyncio.gather(
            TaskRepo.list_by_user(db, user_id, limit, offset),
            TaskRepo.count_by_user(db, user_id),
        )
        items = [
            {
                "id": str(t.id),
                "batch_id": str(t.batch_id),
                "type": t.type,
                "status": t.status,
                "created_at": t.created_at.isoformat(),
            }
            for t in tasks
        ]
        return items, total

    @staticmethod
    async def get_task(db: AsyncSession, task_id: uuid.UUID, user_id: uuid.UUID) -> dict | None:
        task = await TaskRepo.get_by_id(db, task_id, user_id)
        if not task:
            return None
        return {
            "id": str(task.id),
            "batch_id": str(task.batch_id),
            "type": task.type,
            "status": task.status,
            "error_message": task.error_message,
            "created_at": task.created_at.isoformat(),
            "updated_at": task.updated_at.isoformat(),
        }

    @staticmethod
    async def retry_task(db: AsyncSession, task_id: uuid.UUID, user_id: uuid.UUID) -> dict:
        task = await TaskRepo.get_by_id(db, task_id, user_id)
        if not task:
            raise HTTPException(
                status_code=404,
                detail={"code": "TASK_NOT_FOUND", "message": "Task not found", "details": {}},
            )

        await TaskRepo.update_status(db, task_id, "pending", error_message=None)
        await db.commit()  # commit before Celery dispatch so worker can see the reset status

        from app.tasks.title_gen import generate_title_task
        celery_task = generate_title_task.delay(str(task_id))
        await TaskRepo.update_status(db, task_id, "pending", celery_task_id=celery_task.id)
        await db.commit()

        job = task.title_gen_job
        return {"task_id": str(task_id), "language": job.language if job else "", "status": "pending"}
