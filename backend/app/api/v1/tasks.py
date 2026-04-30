from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user, parse_uuid
from app.models.user import User
from app.schemas.common import PagedOut, PageParams
from app.schemas.tasks import TaskDetailOut, TaskOut
from app.services.task_service import TaskService

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.get("", response_model=PagedOut[TaskOut])
async def list_tasks(
    params: Annotated[PageParams, Depends()],
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    items, total = await TaskService.list_tasks(
        db, current_user.id, limit=params.page_size, offset=params.offset
    )
    return PagedOut(items=items, total=total, page=params.page, page_size=params.page_size)


@router.get("/{task_id}", response_model=TaskDetailOut)
async def get_task(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    tid = parse_uuid(task_id, "TASK_NOT_FOUND")
    task = await TaskService.get_task(db, tid, current_user.id)
    if not task:
        raise HTTPException(
            status_code=404,
            detail={"code": "TASK_NOT_FOUND", "message": "Task not found", "details": {}},
        )
    return TaskDetailOut(**task)
