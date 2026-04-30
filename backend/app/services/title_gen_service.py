"""Title generation service: pipeline and batch creation."""
import asyncio
import base64
import uuid
from pathlib import Path
from typing import Callable

from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters import get_all_language_codes
from app.adapters.ai import generate_image, registry
from app.adapters.bg_remove import remove_background
from app.adapters.composite import composite_title
from app.adapters.storage import storage
from app.core.config import settings
from app.models.user import User
from app.repositories.task_repo import TaskRepo
from app.repositories.title_gen_repo import TitleGenRepo
from app.repositories.upload_repo import UploadRepo

STYLE_PROBE_PROMPT = """\
Analyze this title image and describe the visual design style of the LETTERFORMS ONLY.
Ignore any background, board, plaque, panel, canvas, atmospheric glow, haze, fog, or shadow behind or around the text — describe only what belongs to the letters themselves.

Output a single dense English paragraph suitable for use in an image generation prompt. Be precise and generative.

Cover only the following aspects of the letterforms themselves:
- Stroke weight and overall letter mass: is the typeface HEAVY/BOLD or light/thin?
- Letter dimensionality: flat / subtly embossed / 3D beveled / carved / extruded
- Material and surface texture: what the letter surfaces look like
- Lighting on the letterforms: highlight direction and placement
- Color palette of the letters: fill color, stroke or outline color, any gradients
- Special effects ON or immediately around the letters: cracks, distress, wear, abrasion
- Typography character: serif style, stroke weight contrast, condensed or expanded proportions
- Composition scale: how large the text fills the frame
- Overall cinematic / genre mood

Do NOT mention or describe: background color, background texture, atmospheric glow or haze behind the text.

Output ONLY the style description paragraph — no headers, no preamble, no explanation.\
"""

PROMPT_TEMPLATE = """\
Generate a high-resolution standalone title graphic. Output as PNG with a perfectly solid flat background color #00FF00 / RGB(0,255,0). No transparency.

== STYLE (letterforms only) ==
{style_desc}

== TEXT ==
Exact text to render: {target_text}
Language: {language}
Reproduce every character exactly — do not add, omit, alter, or paraphrase any character.
For non-Latin scripts (Japanese, Korean, Thai, Arabic, Cyrillic, etc.): preserve native glyph structure but apply the same stroke weight, surface texture, distress level, and cinematic drama as the style description above.

== LAYOUT ==
{layout_hint}
Maximum lines: 2
Scale: Render the title LARGE — main-title proportions. The text block must fill 85–95% of the frame width.

== TECHNICAL REQUIREMENTS ==
- Background: solid flat uniform #00FF00 / RGB(0,255,0). Completely uniform — absolutely no gradients, no vignette, no noise, no texture.
- Letterform weight: HEAVY and BOLD — thick main strokes with substantial visual mass
- No drop shadow, outer glow, halo, blur, or soft edge of any kind — letter edges must be hard and crisp
- No backing plate, brush stroke, banner, badge, ink splash, or any non-text carrier element
- Centered composition, complete and uncropped
- Output ready as an isolated title layer for poster compositing
{extra_prompt}\
"""

LAYOUT_HINT = (
    "Title is placed in the horizontal title area of a poster. "
    "Render text LARGE to fill 85–95% of frame width. "
    "For CJK languages prefer single line. "
    "For Latin/Cyrillic, break at natural grammatical boundaries only if text is long — never mid-word."
)


from app.core.exceptions import AppError


class TitleGenError(AppError):
    pass


def _build_prompt(target_text: str, language: str, style_desc: str, extra_prompt: str = "") -> str:
    rendered_text = target_text.replace("|", "\n")
    return PROMPT_TEMPLATE.format(
        style_desc=style_desc or "(no style reference available)",
        target_text=rendered_text,
        language=language,
        layout_hint=LAYOUT_HINT,
        extra_prompt=extra_prompt,
    )


async def create_batch(
    db: AsyncSession,
    user: User,
    batch_id: uuid.UUID,
    style_upload_id: uuid.UUID,
    poster_upload_id: uuid.UUID | None,
    languages: list[dict],
    title_width_ratio: float = 0.88,
    title_bottom_offset_ratio: float = 0.10,
) -> list[dict]:
    valid_codes = get_all_language_codes()

    style_upload = await UploadRepo.get_by_id(db, style_upload_id, user.id)
    if not style_upload:
        raise TitleGenError("TITLE_GEN_UPLOAD_NOT_FOUND", "Style upload not found", 404)

    if poster_upload_id:
        poster_upload = await UploadRepo.get_by_id(db, poster_upload_id, user.id)
        if not poster_upload:
            raise TitleGenError("TITLE_GEN_UPLOAD_NOT_FOUND", "Poster upload not found", 404)

    results = []
    for lang_spec in languages:
        lang_code = lang_spec.get("language", "")
        if lang_code not in valid_codes:
            raise TitleGenError("TITLE_GEN_INVALID_LANGUAGE", f"Language '{lang_code}' not supported", 400)

        task = await TaskRepo.create(db, user_id=user.id, batch_id=batch_id)
        await TitleGenRepo.create_job(
            db,
            task_id=task.id,
            style_upload_id=style_upload_id,
            poster_upload_id=poster_upload_id,
            target_text=lang_spec.get("target_text", ""),
            language=lang_code,
            extra_prompt=lang_spec.get("extra_prompt", ""),
            highlighted_words=lang_spec.get("highlighted_words", ""),
            model=lang_spec.get("model", "dall-e-3"),
            batch_size=lang_spec.get("batch_size", 1),
            title_width_ratio=title_width_ratio,
            title_bottom_offset_ratio=title_bottom_offset_ratio,
        )
        await db.commit()  # commit before enqueue so worker can read the task

        from app.tasks.title_gen import generate_title_task
        celery_task = generate_title_task.delay(str(task.id))
        await TaskRepo.update_status(db, task.id, "pending", celery_task_id=celery_task.id)

        results.append({"task_id": str(task.id), "language": lang_code, "status": "pending"})

    return results


async def run_pipeline(task_id: uuid.UUID, session_factory: Callable | None = None) -> None:
    """Run the 4-step pipeline for a single task. Called from Celery task."""
    if session_factory is None:
        from app.core.database import AsyncSessionLocal
        session_factory = AsyncSessionLocal

    async with session_factory() as db:
        task = await TaskRepo.get_by_id_any(db, task_id)
        if not task:
            return

        await TaskRepo.update_status(db, task_id, "running")
        await db.commit()  # SSE polling needs to see "running" immediately

        try:
            job = await TitleGenRepo.get_job(db, task_id)
            if not job:
                raise RuntimeError("TitleGenJob not found")

            style_upload = await UploadRepo.get_by_id_any_user(db, job.style_upload_id)
            if not style_upload:
                raise RuntimeError("Style upload not found")

            style_data = storage.read(style_upload.file_path)

            # Step 1: Style probe
            from openai import OpenAI
            client = OpenAI(api_key=settings.OPENAI_API_KEY)

            b64_style = base64.b64encode(style_data).decode()
            mime = style_upload.mime_type
            style_response = client.chat.completions.create(
                model="gpt-4o",
                messages=[{
                    "role": "user",
                    "content": [
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{mime};base64,{b64_style}",
                                "detail": "high",
                            },
                        },
                        {"type": "text", "text": STYLE_PROBE_PROMPT},
                    ],
                }],
                max_tokens=1000,
            )
            style_desc = style_response.choices[0].message.content or ""

            # Step 2: Image generation
            prompt = _build_prompt(job.target_text, job.language, style_desc, job.extra_prompt)
            await TitleGenRepo.update_assembled_prompt(db, task_id, prompt)
            await db.commit()

            model_cfg = registry.get_model_config(job.model)
            extra: dict = {}
            if model_cfg.native_transparency:
                extra["background"] = "transparent"
            else:
                extra["response_format"] = "b64_json"

            title_bytes_list = generate_image(
                model_id=job.model,
                prompt=prompt,
                n=1,
                size="1024x1024",
                **extra,
            )
            title_bytes = title_bytes_list[0]

            # Step 3: Background removal (skip if model already outputs transparent PNG)
            if model_cfg.native_transparency:
                transparent_bytes = title_bytes
            else:
                transparent_bytes = remove_background(title_bytes)
            transparent_rel, _ = storage.save_output(transparent_bytes, "transparent", ".png")
            await TitleGenRepo.add_result(db, task_id, "transparent_png", transparent_rel, order_index=0)
            await db.commit()  # SSE polling sees the transparent result

            # Step 4: Composite (if poster provided)
            if job.poster_upload_id:
                poster_upload = await UploadRepo.get_by_id_any_user(db, job.poster_upload_id)
                if poster_upload:
                    poster_data = storage.read(poster_upload.file_path)
                    composite_bytes = composite_title(
                        poster_data,
                        transparent_bytes,
                        job.title_width_ratio,
                        job.title_bottom_offset_ratio,
                    )
                    composite_rel, _ = storage.save_output(composite_bytes, "composite", ".jpg")
                    await TitleGenRepo.add_result(db, task_id, "composite_jpg", composite_rel, order_index=1)
                    await db.commit()  # SSE polling sees the composite result

            await TaskRepo.update_status(db, task_id, "done")
            await db.commit()

        except Exception as exc:
            await TaskRepo.update_status(db, task_id, "failed", error_message=str(exc))
            await db.commit()  # must commit before raise — otherwise rollback discards the "failed" status
            raise
