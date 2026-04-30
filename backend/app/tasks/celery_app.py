from celery import Celery
from app.core.config import settings

celery_app = Celery(
    "title_gen",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
    include=["app.tasks.title_gen", "app.tasks.image_gen"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    # Timeout: 5-minute soft limit warns the task; 10-minute hard limit kills it
    task_soft_time_limit=300,
    task_time_limit=600,
    # Retry: 3 attempts, 60-second backoff
    task_max_retries=3,
    task_default_retry_delay=60,
    # Result expiry: keep results 24 hours
    result_expires=86400,
)
