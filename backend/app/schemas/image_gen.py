from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel


class CreateTaskRequest(BaseModel):
    model_id: str
    prompt: str
    ref_image_upload_id: Optional[str] = None
    params: dict[str, Any] = {}


class TaskCreatedOut(BaseModel):
    task_id: str
    status: str


class ResultOut(BaseModel):
    id: str
    order_index: int
    url: str


class TaskDetailOut(BaseModel):
    task_id: str
    prompt: str
    model_id: str
    status: str
    mode: str
    created_at: datetime
    results: list[ResultOut] = []
    error_message: Optional[str] = None


class TaskListOut(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[TaskDetailOut]
