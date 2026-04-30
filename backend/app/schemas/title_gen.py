from datetime import datetime
from typing import Optional
from pydantic import BaseModel


class LanguageJobRequest(BaseModel):
    language: str
    target_text: str
    extra_prompt: str = ""
    highlighted_words: str = ""
    batch_size: int = 1
    model: str = "dall-e-3"


class CreateBatchRequest(BaseModel):
    batch_id: str
    style_upload_id: str
    poster_upload_id: Optional[str] = None
    languages: list[LanguageJobRequest]
    title_width_ratio: float = 0.88
    title_bottom_offset_ratio: float = 0.10


class TaskStatusOut(BaseModel):
    task_id: str
    language: str
    status: str


class CreateBatchOut(BaseModel):
    tasks: list[TaskStatusOut]


class ResultOut(BaseModel):
    id: str
    result_type: str
    url: str
    order_index: int = 0


class TaskDetailOut(BaseModel):
    task_id: str
    language: str
    status: str
    error_message: Optional[str] = None
    results: list[ResultOut] = []


class BatchDetailOut(BaseModel):
    batch_id: str
    tasks: list[TaskDetailOut]


class BatchSummaryOut(BaseModel):
    batch_id: str
    created_at: datetime
    status: str
    language_count: int
    done_count: int


class BatchListOut(BaseModel):
    batches: list[BatchSummaryOut]
    total: int
    page: int
    page_size: int
