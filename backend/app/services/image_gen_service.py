"""Image generation service: task creation and pipeline."""
import uuid
from typing import Any, Callable

from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.ai import edit_image, generate_image, registry
from app.adapters.storage import storage
from app.core.exceptions import AppError
from app.models.user import User
from app.repositories.image_gen_repo import ImageGenRepo
from app.repositories.task_repo import TaskRepo
from app.repositories.upload_repo import UploadRepo


class ImageGenError(AppError):
    pass


async def create_task(
    db: AsyncSession,
    user: User,
    model_id: str,
    prompt: str,
    user_params: dict[str, Any],
    ref_image_upload_id: uuid.UUID | None,
) -> dict:
    # Validate model
    try:
        model_cfg = registry.get_model_config(model_id)
    except KeyError:
        raise ImageGenError("MODEL_NOT_AVAILABLE", f"Model '{model_id}' not found", 422)

    # Validate params keys
    allowed_keys = {p["name"] for p in model_cfg.params}
    invalid = set(user_params.keys()) - allowed_keys
    if invalid:
        raise ImageGenError("IMAGE_GEN_INVALID_PARAM", f"Unsupported params: {invalid}", 422)

    # Validate ref image and edit support
    if ref_image_upload_id:
        ref_upload = await UploadRepo.get_by_id(db, ref_image_upload_id, user.id)
        if not ref_upload:
            raise ImageGenError("IMAGE_GEN_UPLOAD_NOT_FOUND", "Reference image not found", 400)
        if not model_cfg.supports_edit:
            raise ImageGenError("IMAGE_GEN_EDIT_NOT_SUPPORTED", f"{model_id} does not support edit mode", 400)

    # Merge user params with model defaults
    merged_params: dict[str, Any] = {p["name"]: p["default"] for p in model_cfg.params}
    merged_params.update(user_params)

    mode = "edit" if ref_image_upload_id else "generate"
    task = await TaskRepo.create(db, user_id=user.id, batch_id=uuid.uuid4(), task_type="image_gen")
    await ImageGenRepo.create_job(
        db,
        task_id=task.id,
        prompt=prompt,
        model_id=model_id,
        mode=mode,
        params=merged_params,
        ref_image_upload_id=ref_image_upload_id,
    )
    await db.commit()

    from app.tasks.image_gen import generate_image_task
    celery_task = generate_image_task.delay(str(task.id))
    await TaskRepo.update_status(db, task.id, "pending", celery_task_id=celery_task.id)
    await db.commit()

    return {"task_id": str(task.id), "status": "pending"}


async def run_pipeline(task_id: uuid.UUID, session_factory: Callable | None = None) -> None:
    """Run the image generation pipeline for a single task. Called from Celery."""
    if session_factory is None:
        from app.core.database import AsyncSessionLocal
        session_factory = AsyncSessionLocal

    async with session_factory() as db:
        task = await TaskRepo.get_by_id_any(db, task_id)
        if not task:
            return

        await TaskRepo.update_status(db, task_id, "running")
        await db.commit()

        try:
            job = await ImageGenRepo.get_job(db, task_id)
            if not job:
                raise RuntimeError("ImageGenJob not found")

            # Extract n and size; remaining params go to the model as extra kwargs
            params = dict(job.params)
            n = int(params.pop("n", 1))
            size = str(params.pop("size", "1024x1024"))
            output_format = params.get("output_format", "png")
            ext = f".{output_format}"

            if job.mode == "edit":
                model_cfg = registry.get_model_config(job.model_id)
                if not model_cfg.supports_edit:
                    raise ImageGenError("IMAGE_GEN_EDIT_NOT_SUPPORTED", f"{job.model_id} does not support edit", 400)

                ref_upload = await UploadRepo.get_by_id_any_user(db, job.ref_image_upload_id)
                if not ref_upload:
                    raise RuntimeError("Reference image upload not found")
                image_bytes_data = storage.read(ref_upload.file_path)

                # Remove output_format from extra_params for edit endpoint (not a valid param)
                edit_extra = {k: v for k, v in params.items() if k != "output_format"}
                images = edit_image(job.model_id, job.prompt, image_bytes_data, n=n, size=size, **edit_extra)
            else:
                images = generate_image(job.model_id, job.prompt, n=n, size=size, **params)

            for i, img_bytes in enumerate(images):
                rel_path, _ = storage.save_output(img_bytes, "image_gen", ext)
                await ImageGenRepo.add_result(db, task_id, rel_path, order_index=i)
                await db.commit()  # SSE polling sees each result as it arrives

            await TaskRepo.update_status(db, task_id, "done")
            await db.commit()

        except Exception as exc:
            await TaskRepo.update_status(db, task_id, "failed", error_message=str(exc))
            await db.commit()  # commit before raise — rollback would discard "failed" status
            raise
