"""Image generation API routes."""
import asyncio
import json
from pathlib import Path
from typing import Annotated, AsyncGenerator

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.storage import storage
from app.core.database import AsyncSessionLocal, get_db
from app.core.deps import get_current_user, parse_uuid
from app.models.user import User
from app.repositories.image_gen_repo import ImageGenRepo
from app.repositories.task_repo import TaskRepo
from app.schemas.common import PageParams
from app.schemas.image_gen import (
    CreateTaskRequest,
    ResultOut,
    TaskCreatedOut,
    TaskDetailOut,
    TaskListOut,
)
from app.services.image_gen_service import create_task

router = APIRouter(prefix="/image-gen", tags=["image-gen"])

_MEDIA_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


@router.post("/tasks", response_model=TaskCreatedOut, status_code=202)
async def create_task_endpoint(
    body: CreateTaskRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ref_id = parse_uuid(body.ref_image_upload_id, "IMAGE_GEN_UPLOAD_NOT_FOUND") if body.ref_image_upload_id else None
    result = await create_task(
        db,
        user=current_user,
        model_id=body.model_id,
        prompt=body.prompt,
        user_params=body.params,
        ref_image_upload_id=ref_id,
    )
    return TaskCreatedOut(**result)


@router.get("/tasks/{task_id}/stream")
async def stream_task(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    tid = parse_uuid(task_id, "IMAGE_GEN_NOT_FOUND")
    task = await TaskRepo.get_by_id_any(db, tid)
    if not task:
        raise HTTPException(status_code=404, detail={"code": "IMAGE_GEN_NOT_FOUND", "message": "Task not found", "details": {}})
    if task.user_id != current_user.id:
        raise HTTPException(status_code=403, detail={"code": "IMAGE_GEN_FORBIDDEN", "message": "Access denied", "details": {}})

    async def event_generator() -> AsyncGenerator[str, None]:
        last_status = None
        last_result_count = 0
        terminal = {"done", "failed"}

        # Push any already-existing results before entering the poll loop
        async with AsyncSessionLocal() as sess:
            existing = await ImageGenRepo.list_results(sess, tid)
            for r in existing:
                url = f"/api/v1/image-gen/results/{r.id}/download"
                data = json.dumps({"event": "result_ready", "task_id": task_id, "order_index": r.order_index, "result": {"id": str(r.id), "url": url}})
                yield f"event: result_ready\ndata: {data}\n\n"
            last_result_count = len(existing)

        while True:
            async with AsyncSessionLocal() as sess:
                t = await TaskRepo.get_by_id_any(sess, tid)
                if not t:
                    break

                if t.status != last_status:
                    last_status = t.status
                    data = json.dumps({"event": "status_change", "task_id": task_id, "status": t.status})
                    yield f"event: status_change\ndata: {data}\n\n"

                results = await ImageGenRepo.list_results(sess, tid)
                if len(results) > last_result_count:
                    for r in results[last_result_count:]:
                        url = f"/api/v1/image-gen/results/{r.id}/download"
                        data = json.dumps({"event": "result_ready", "task_id": task_id, "order_index": r.order_index, "result": {"id": str(r.id), "url": url}})
                        yield f"event: result_ready\ndata: {data}\n\n"
                    last_result_count = len(results)

                if t.status in terminal:
                    all_results = [
                        {"id": str(r.id), "order_index": r.order_index, "url": f"/api/v1/image-gen/results/{r.id}/download"}
                        for r in results
                    ]
                    if t.status == "done":
                        data = json.dumps({"event": "task_done", "task_id": task_id, "results": all_results})
                        yield f"event: task_done\ndata: {data}\n\n"
                    else:
                        data = json.dumps({"event": "task_failed", "task_id": task_id, "error": t.error_message})
                        yield f"event: task_failed\ndata: {data}\n\n"
                    break

            await asyncio.sleep(0.5)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/tasks", response_model=TaskListOut)
async def list_tasks(
    params: Annotated[PageParams, Depends()],
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows, total = await asyncio.gather(
        ImageGenRepo.list_tasks(db, current_user.id, limit=params.page_size, offset=params.offset),
        ImageGenRepo.count_tasks(db, current_user.id),
    )

    items = []
    for task, job, results in rows:
        if not job:
            continue
        items.append(TaskDetailOut(
            task_id=str(task.id),
            prompt=job.prompt,
            model_id=job.model_id,
            status=task.status,
            mode=job.mode,
            created_at=task.created_at,
            error_message=task.error_message,
            results=[
                ResultOut(id=str(r.id), order_index=r.order_index, url=f"/api/v1/image-gen/results/{r.id}/download")
                for r in results
            ],
        ))

    return TaskListOut(total=total, page=params.page, page_size=params.page_size, items=items)


@router.get("/results/{result_id}/download")
async def download_result(
    result_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rid = parse_uuid(result_id, "IMAGE_GEN_RESULT_NOT_FOUND")
    result = await ImageGenRepo.get_result(db, rid)
    if not result:
        raise HTTPException(status_code=404, detail={"code": "IMAGE_GEN_RESULT_NOT_FOUND", "message": "Result not found", "details": {}})

    task = await TaskRepo.get_by_id_any(db, result.task_id)
    if not task or task.user_id != current_user.id:
        raise HTTPException(status_code=403, detail={"code": "IMAGE_GEN_FORBIDDEN", "message": "Access denied", "details": {}})

    full_path = storage.full_path(result.image_path)
    if not full_path.exists():
        raise HTTPException(status_code=404, detail={"code": "IMAGE_GEN_RESULT_NOT_FOUND", "message": "File not found on disk", "details": {}})

    suffix = Path(result.image_path).suffix.lower()
    media_type = _MEDIA_TYPES.get(suffix, "image/png")
    return FileResponse(str(full_path), media_type=media_type)
