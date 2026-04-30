from datetime import datetime
from typing import Optional
from pydantic import BaseModel


class TaskOut(BaseModel):
    id: str
    batch_id: str
    type: str
    status: str
    created_at: datetime


class TaskDetailOut(BaseModel):
    id: str
    batch_id: str
    type: str
    status: str
    error_message: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class TaskListOut(BaseModel):
    tasks: list[TaskOut]
