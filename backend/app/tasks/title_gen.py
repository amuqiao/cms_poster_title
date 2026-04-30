import asyncio
import uuid

from billiard.exceptions import SoftTimeLimitExceeded
from celery.exceptions import MaxRetriesExceededError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.tasks.celery_app import celery_app


@celery_app.task(
    name="app.tasks.title_gen.generate_title_task",
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    acks_late=True,
)
def generate_title_task(self, task_id: str) -> dict:
    try:
        asyncio.run(_run(task_id))
        return {"task_id": task_id, "status": "done"}
    except SoftTimeLimitExceeded:
        raise self.retry(countdown=120, exc=SoftTimeLimitExceeded("Pipeline exceeded soft time limit"))
    except MaxRetriesExceededError:
        return {"task_id": task_id, "status": "failed", "reason": "max_retries_exceeded"}
    except Exception as exc:
        raise self.retry(exc=exc)


async def _run(task_id: str) -> None:
    # NullPool ensures no connection is reused across asyncio.run() boundaries.
    engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        from app.services.title_gen_service import run_pipeline
        await run_pipeline(uuid.UUID(task_id), session_factory)
    finally:
        await engine.dispose()
