"""Title generation API routes."""
import asyncio
import json
from typing import Annotated, AsyncGenerator

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.storage import storage
from app.core.database import AsyncSessionLocal, get_db
from app.core.deps import get_current_user, parse_uuid
from app.models.user import User
from app.repositories.task_repo import TaskRepo
from app.repositories.title_gen_repo import TitleGenRepo
from app.schemas.common import PagedOut, PageParams
from app.schemas.title_gen import (
    BatchDetailOut,
    BatchListOut,
    BatchSummaryOut,
    CreateBatchOut,
    CreateBatchRequest,
    ResultOut,
    TaskDetailOut,
    TaskStatusOut,
)
from app.services.task_service import TaskService
from app.services.title_gen_service import create_batch

router = APIRouter(prefix="/title-gen", tags=["title-gen"])


@router.post("/batches", response_model=CreateBatchOut)
async def create_batch_endpoint(
    body: CreateBatchRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    batch_id = parse_uuid(body.batch_id, "TITLE_GEN_INVALID_UUID")
    style_id = parse_uuid(body.style_upload_id, "TITLE_GEN_INVALID_UUID")
    poster_id = parse_uuid(body.poster_upload_id, "TITLE_GEN_INVALID_UUID") if body.poster_upload_id else None

    task_list = await create_batch(
        db,
        user=current_user,
        batch_id=batch_id,
        style_upload_id=style_id,
        poster_upload_id=poster_id,
        languages=[l.model_dump() for l in body.languages],
        title_width_ratio=body.title_width_ratio,
        title_bottom_offset_ratio=body.title_bottom_offset_ratio,
    )
    return CreateBatchOut(tasks=[TaskStatusOut(**t) for t in task_list])


@router.get("/batches", response_model=BatchListOut)
async def list_batches(
    params: Annotated[PageParams, Depends()],
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    batches, total = await asyncio.gather(
        TaskRepo.list_batches(db, current_user.id, limit=params.page_size, offset=params.offset),
        TaskRepo.count_batches(db, current_user.id),
    )
    return BatchListOut(
        batches=[BatchSummaryOut(**b) for b in batches],
        total=total,
        page=params.page,
        page_size=params.page_size,
    )


@router.get("/batches/{batch_id}", response_model=BatchDetailOut)
async def get_batch(
    batch_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    bid = parse_uuid(batch_id, "TITLE_GEN_NOT_FOUND")
    tasks = await TaskRepo.list_by_batch(db, bid, current_user.id)
    if not tasks:
        raise HTTPException(
            status_code=404,
            detail={"code": "TITLE_GEN_NOT_FOUND", "message": "Batch not found", "details": {}},
        )

    task_details = []
    for task in tasks:
        job = await TitleGenRepo.get_job(db, task.id)
        results = [
            ResultOut(
                id=str(r.id),
                result_type=r.result_type,
                url=f"/api/v1/title-gen/results/{r.id}/download",
                order_index=r.order_index,
            )
            for r in (job.results if job else [])
        ]
        task_details.append(TaskDetailOut(
            task_id=str(task.id),
            language=job.language if job else "",
            status=task.status,
            error_message=task.error_message,
            results=results,
        ))

    return BatchDetailOut(batch_id=batch_id, tasks=task_details)


@router.get("/jobs/{task_id}/stream")
async def stream_task(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    tid = parse_uuid(task_id, "TITLE_GEN_NOT_FOUND")
    task = await TaskRepo.get_by_id(db, tid, current_user.id)
    if not task:
        raise HTTPException(
            status_code=404,
            detail={"code": "TITLE_GEN_NOT_FOUND", "message": "Task not found", "details": {}},
        )

    async def event_generator() -> AsyncGenerator[str, None]:
        last_status = None
        last_result_count = 0
        terminal = {"done", "failed"}

        while True:
            async with AsyncSessionLocal() as sess:
                t = await TaskRepo.get_by_id_any(sess, tid)
                if not t:
                    break

                if t.status != last_status:
                    last_status = t.status
                    data = json.dumps({"status": t.status, "task_id": task_id})
                    yield f"event: status_change\ndata: {data}\n\n"

                results = await TitleGenRepo.list_results(sess, tid)
                if len(results) > last_result_count:
                    for r in results[last_result_count:]:
                        url = f"/api/v1/title-gen/results/{r.id}/download"
                        data = json.dumps({"id": str(r.id), "type": r.result_type, "url": url, "order_index": r.order_index})
                        yield f"event: result_ready\ndata: {data}\n\n"
                    last_result_count = len(results)

                if t.status in terminal:
                    all_results = [
                        {"id": str(r.id), "result_type": r.result_type, "url": f"/api/v1/title-gen/results/{r.id}/download", "order_index": r.order_index}
                        for r in results
                    ]
                    if t.status == "done":
                        yield f"event: task_done\ndata: {json.dumps({'results': all_results})}\n\n"
                    else:
                        yield f"event: task_failed\ndata: {json.dumps({'error': t.error_message, 'partial_results': all_results})}\n\n"
                    break

            await asyncio.sleep(0.5)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/jobs/{task_id}/retry", response_model=TaskStatusOut)
async def retry_task(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    tid = parse_uuid(task_id, "TITLE_GEN_NOT_FOUND")
    result = await TaskService.retry_task(db, tid, current_user.id)
    return TaskStatusOut(**result)


@router.get("/results/{result_id}/download")
async def download_result(
    result_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rid = parse_uuid(result_id, "TITLE_GEN_NOT_FOUND")
    result = await TitleGenRepo.get_result(db, rid)
    if not result:
        raise HTTPException(
            status_code=404,
            detail={"code": "TITLE_GEN_NOT_FOUND", "message": "Result not found", "details": {}},
        )

    full_path = storage.full_path(result.image_path)
    if not full_path.exists():
        raise HTTPException(
            status_code=404,
            detail={"code": "TITLE_GEN_NOT_FOUND", "message": "File not found on disk", "details": {}},
        )

    media_type = "image/png" if result.result_type == "transparent_png" else "image/jpeg"
    return FileResponse(str(full_path), media_type=media_type)
