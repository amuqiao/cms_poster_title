"""
婚纱照生成 POC

功能：
    给定多张情侣参考照片，基于 gpt-image-2 批量生成预设场景的婚纱照。
    - 先用视觉模型提取人物外观描述（probe_persons），注入到每个场景 prompt
    - 支持预设场景：民政局登记照、室外草坪、教堂、日系胶片等，写死在 CONFIG
    - 支持抽卡：每个场景生成 N 张，对比择优（同 prompt 多次调用）
    - 多线程并发：所有场景同时调用 API，缩短等待时间
    - 结果输出：
        - output/<timestamp>/
        - 每个场景一个子目录
        - 汇总 report.md

注意：
    gpt-image-2 不保证精确人脸还原。人物外观为近似相似，不是精准复刻。
    如需精准人脸还原，需要走 InstantID / LoRA 等专用方案。

配置方式：
    编辑脚本顶部的 CONFIG 字典，无需命令行参数。
    参考照片放入 ./photos/ 目录，在 ref_images 中填写路径。

运行方式：
    uv sync
    uv run poc_wedding.py

依赖 .env 文件中的 OPENAI_API_KEY。
"""

import base64
import logging
import mimetypes
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from openai import APIConnectionError, APIStatusError, OpenAI

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

# =============================================================================
# CONFIG：在此处管理所有参数
# =============================================================================
CONFIG = {
    # -------------------------------------------------------------------------
    # 参考照片
    # 建议：2-5 张，含清晰正脸，光线均匀
    # -------------------------------------------------------------------------
    "ref_images": [
        "./photos/白色合照.jpg",
        "./photos/乔乔 1.jpg",
        "./photos/丫丫 1.jpg",
        "./photos/丫丫 2.jpg",
        "./photos/丫丫 3.jpg",
        "./photos/丫丫 4.jpg",
        "./photos/丫丫 5.jpg",
        "./photos/丫丫 6.jpg",
        "./photos/丫丫 7.jpg",
    ],

    # -------------------------------------------------------------------------
    # 场景列表
    # 每个场景可单独设置 count / size 覆盖全局值
    # -------------------------------------------------------------------------
    "scenes": [
        {
            "scene_name": "民政局登记照",
            "prompt": (
                "A formal Chinese wedding registration couple portrait, half-body shot (framed from chest/waist up). "
                "The couple stands side by side, both facing directly into the camera, posture straight, smiling warmly. "
                "No hand-holding, no romantic gestures — strictly formal and composed, like an official certificate photo. "
                "Solid bright Chinese red background (鲜艳中国红), clean flat studio lighting, sharp focus throughout. "
                "Centered, symmetrical composition."
            ),
            # 此场景以服装为变体维度，覆盖全局 DRAW_VARIATIONS
            "outfit_variations": [
                (
                    "Outfits — Western formal (西式正装): "
                    "Man in a classic dark navy suit, white dress shirt, and a deep red tie. "
                    "Woman in an elegant bright red formal dress with a modest neckline. "
                    "Both polished and coordinated in color."
                ),
                (
                    "Outfits — Ming dynasty Hanfu, red ceremonial (明制汉服·婚服红): "
                    "Man in a Ming-style round-collar robe (圆领袍) in deep red or dark crimson, "
                    "with a plain woven belt, clean and dignified. "
                    "Woman in a Ming-style Aoqun (袄裙) — a fitted red jacket over a pleated skirt, "
                    "with simple gold embroidery at collar and cuffs, a small hairpin. "
                    "No excessive layering, no theatrical accessories. Elegant and restrained."
                ),
                (
                    "Outfits — Zhongshan suit & formal dress (中山装配正装): "
                    "Man in a classic black or dark grey Zhongshan suit (中山装) with all buttons fastened. "
                    "Woman in a coordinated dark formal dress or a simple structured jacket-and-skirt set. "
                    "Serious, patriotic, historically significant."
                ),
                (
                    "Outfits — Modern minimalist formal (现代简约正装): "
                    "Man in a slim-fit charcoal grey suit, white shirt, no tie. "
                    "Woman in a clean-lined ivory or champagne formal dress, simple cut, no ornamentation. "
                    "Contemporary, understated, sophisticated."
                ),
                (
                    "Outfits — Matching red couple formal (红色情侣礼服): "
                    "Man in a burgundy suit with a white shirt and gold tie. "
                    "Woman in a coordinated deep red formal dress with a modest neckline. "
                    "Festive, bold, visually striking."
                ),
            ],
            "size": "1024x1536",
        },
        {
            "scene_name": "室外草坪",
            "prompt": (
                "A romantic outdoor wedding photo on a lush green lawn under soft golden hour sunlight. "
                "Shallow depth of field, bokeh trees and wildflowers in the background. "
                "The couple stands facing each other, holding hands, gazing with joy and tenderness. "
                "Bride in a flowing white A-line wedding dress, groom in a classic black tuxedo with a white boutonnière. "
                "Bright, airy, warm and joyful atmosphere. Professional editorial wedding photography style."
            ),
            "size": "1536x1024",
        },
        {
            "scene_name": "教堂",
            "prompt": (
                "A grand church wedding ceremony photo inside a magnificent Gothic cathedral. "
                "Tall stained glass windows casting colorful streams of light across the nave. "
                "Ornate stone columns and vaulted ceilings. "
                "The couple stands at the altar facing each other — bride in a white ball gown with a long veil, "
                "groom in a classic black three-piece suit. "
                "Dramatic, elegant, timeless atmosphere. Warm candlelight from chandeliers above."
            ),
            "size": "1024x1536",
        },
        {
            "scene_name": "日系胶片",
            "prompt": (
                "A Japanese analog film photography style romantic couple portrait outdoors. "
                "Soft, slightly desaturated warm color tones, subtle film grain. "
                "Setting: blooming cherry blossom trees lining a quiet sunlit path, or a cozy café terrace. "
                "The couple share a natural candid moment — laughing, embracing, or walking hand in hand. "
                "Light leak effect along edges. Vintage Kodak Portra 400 or Fuji Pro 400H film aesthetic. "
                "Casual, intimate, dreamy."
            ),
            "size": "1024x1536",
        },
        {
            "scene_name": "湖边",
            "prompt": (
                "A romantic lakeside wedding portrait at golden hour. "
                "A calm, glassy lake reflects the warm amber and pink sky. "
                "Weeping willows and reeds frame the edges softly. "
                "The couple stands at the water's edge, the bride's white gown and veil catching the breeze, "
                "groom in a light beige or navy suit. "
                "They face each other, holding both hands. "
                "Serene, poetic, painterly atmosphere. Soft warm backlight."
            ),
            "size": "1536x1024",
        },
        {
            "scene_name": "海边",
            "prompt": (
                "A cinematic seaside wedding portrait shot at sunset. "
                "Rocky coastline with waves crashing gently in the background, "
                "dramatic orange and purple sky reflected on wet sand. "
                "The couple stands close together facing the horizon, wind in their hair. "
                "Bride in a flowing chiffon white dress, groom in a linen suit. "
                "Epic, emotional, wide-angle composition. Salt air and golden light."
            ),
            "size": "1536x1024",
        },
        {
            "scene_name": "沙滩",
            "prompt": (
                "A tropical beach wedding photo on a pristine white sand beach. "
                "Turquoise-blue ocean water and gentle waves in the background, clear sunny sky. "
                "The couple walks barefoot along the shoreline, laughing and carefree. "
                "Bride in a light flowing sundress or simple beach wedding gown, "
                "groom in white linen shirt and light trousers. "
                "Bright, sunny, joyful tropical atmosphere. Warm midday light."
            ),
            "size": "1536x1024",
        },
    ],

    # -------------------------------------------------------------------------
    # 出图配置
    # -------------------------------------------------------------------------

    # 指定本次运行哪些场景（填 scene_name）；空列表 = 全部运行
    # 示例：["民政局登记照", "日系胶片"]
    "active_scenes": ["民政局登记照"],

    # 每个场景生成几张（抽卡数），可被单个 scene 的 count 字段覆盖
    "count": 6,

    # 追加到每个场景 prompt 末尾的通用约束
    "extra_prompt": (
        "Photorealistic, high resolution, professional wedding photography quality. "
        "The two people in the generated image should closely resemble the couple in the reference photos — "
        "preserve their facial features, hair, and overall appearance as faithfully as possible."
    ),

    # 并发线程数
    "workers": 4,

    # 输出根目录
    "output_dir": "./output",

    # -------------------------------------------------------------------------
    # 模型配置
    # -------------------------------------------------------------------------
    "response_model": "gpt-5.4",
    "image_model": "gpt-image-2",

    # -------------------------------------------------------------------------
    # 图像工具参数
    # -------------------------------------------------------------------------

    # input_fidelity: None / "low" / "high"（gpt-image-2 暂不支持）
    "input_fidelity": None,

    # input_image_detail: "low" / "high" / "auto" / "original"
    "input_image_detail": "high",

    # background: "auto" / "opaque" / "transparent"
    "background": "auto",

    # output_format: "png" / "jpeg" / "webp"
    # 婚纱照用 jpeg 即可，体积更小
    "output_format": "jpeg",

    # quality: "low" / "medium" / "high" / "auto"
    "quality": "high",

    # size: 全局默认；各 scene 可单独覆盖
    # 可选："auto" / "1024x1024" / "1024x1536" / "1536x1024"
    "size": "1024x1536",

    # action: "auto" / "generate" / "edit"
    # edit 模式更倾向于参考输入图的内容
    "action": "edit",

    "moderation": None,
    "output_compression": None,
    "partial_images": None,

    # -------------------------------------------------------------------------
    # 稳定性参数
    # -------------------------------------------------------------------------
    "request_timeout_sec": 180,
    "server_error_retries": 3,
    "retry_backoff_sec": 2.0,
    "retry_backoff_factor": 2.0,
}
# =============================================================================

PERSON_PROBE_PROMPT = """\
Analyze these reference photos of a couple and write a concise visual description of both people \
for direct injection into an image generation prompt. Be specific and generative.

Cover for each person:
- Approximate age range
- Hair: color, length, style
- Facial features: face shape, eye color/shape, notable characteristics
- Skin tone
- Body build / height impression if visible

Also note the overall dynamic and vibe of the couple together.

Output ONLY a single dense English paragraph — no headers, no labels, no preamble, no explanation.\
"""

SCENE_PROMPT_TEMPLATE = """\
Generate a professional wedding photo.

== PEOPLE (from reference photos — preserve their appearance as closely as possible) ==
{person_desc}

== SCENE & STYLE ==
{scene_prompt}

== CREATIVE DIRECTION FOR THIS DRAW ==
{variation}

== ADDITIONAL REQUIREMENTS ==
{extra_prompt}\
"""

# 每次抽卡按序号轮转，给模型不同的构图/姿势/镜头方向
# 确保同一场景多张出图有明显视觉差异
DRAW_VARIATIONS = [
    (
        "Composition: full-body wide shot — show the complete environment, couple occupies roughly 1/3 of frame. "
        "Camera: eye level. Pose: couple walking side by side naturally, looking ahead or at each other mid-step."
    ),
    (
        "Composition: mid-shot from waist up, environment softly blurred. "
        "Camera: slight low angle (heroic, flattering). Pose: couple facing each other, one gently cupping the other's face."
    ),
    (
        "Composition: intimate close-up portrait — faces and upper chest only, very shallow depth of field. "
        "Camera: eye level. Pose: foreheads nearly touching, eyes closed, tender and quiet moment."
    ),
    (
        "Composition: environmental portrait — couple from behind, viewed from a distance, landscape dominates 2/3 of frame. "
        "Camera: slightly elevated. Pose: both looking out at the scene ahead, arms around each other."
    ),
    (
        "Composition: candid dynamic shot — slight motion, spontaneous feel. "
        "Camera: slightly wide, handheld aesthetic. Pose: couple laughing openly, one spinning or dipping the other."
    ),
]


def encode_image_as_data_url(image_path: str) -> str:
    mime_type, _ = mimetypes.guess_type(image_path)
    if mime_type is None:
        mime_type = "application/octet-stream"
    image_bytes = Path(image_path).read_bytes()
    image_base64 = base64.b64encode(image_bytes).decode("utf-8")
    return f"data:{mime_type};base64,{image_base64}"


def probe_persons(
    client: OpenAI,
    ref_image_paths: list[str],
    response_model: str,
    input_image_detail: str,
    request_timeout_sec: float,
) -> str:
    """One-shot vision call to extract a locked appearance description of the couple.

    Called once before all scene generation. Result is injected into every scene prompt
    so the model has consistent character context across all calls.
    """
    content: list[dict] = []
    for path in ref_image_paths:
        content.append({
            "type": "input_image",
            "image_url": encode_image_as_data_url(path),
            "detail": input_image_detail,
        })
    content.append({"type": "input_text", "text": PERSON_PROBE_PROMPT})

    response = client.responses.create(
        model=response_model,
        input=[{"role": "user", "content": content}],
        timeout=request_timeout_sec,
    )
    for item in response.output:
        if getattr(item, "type", None) == "message":
            for c in getattr(item, "content", []):
                if getattr(c, "type", None) == "output_text":
                    return c.text.strip()
    raise RuntimeError(f"probe_persons 未返回文本，response={response}")


def generate_scene(
    client: OpenAI,
    scene_name: str,
    scene_prompt: str,
    ref_image_paths: list[str],
    person_desc: str,
    extra_prompt: str,
    draw_variations: list[str],
    count: int,
    scene_output_dir: Path,
    response_model: str,
    image_model: str,
    input_fidelity: str | None,
    input_image_detail: str,
    background: str,
    output_format: str,
    quality: str,
    size: str,
    action: str,
    moderation: str | None,
    output_compression: int | None,
    partial_images: int | None,
    request_timeout_sec: float,
    server_error_retries: int,
    retry_backoff_sec: float,
    retry_backoff_factor: float,
) -> list[Path]:
    log.info("开始生成  [%s]  共 %d 张", scene_name, count)
    saved: list[Path] = []

    for i in range(count):
        variation = draw_variations[i % len(draw_variations)]
        prompt = SCENE_PROMPT_TEMPLATE.format(
            person_desc=person_desc,
            scene_prompt=scene_prompt,
            variation=variation,
            extra_prompt=extra_prompt,
        )
        log.info("  调用 API  [%s] 第 %d/%d 张  构图：%s", scene_name, i + 1, count, variation[:60])

        content: list[dict] = [{"type": "input_text", "text": prompt}]
        for ref_path in ref_image_paths:
            content.append({
                "type": "input_image",
                "image_url": encode_image_as_data_url(ref_path),
                "detail": input_image_detail,
            })

        tool: dict = {
            "type": "image_generation",
            "model": image_model,
            "action": action,
            "output_format": output_format,
            "quality": quality,
            "size": size,
            "background": background,
        }
        if input_fidelity:
            tool["input_fidelity"] = input_fidelity
        if moderation:
            tool["moderation"] = moderation
        if output_compression is not None:
            tool["output_compression"] = output_compression
        if partial_images is not None:
            tool["partial_images"] = partial_images

        last_error: Exception | None = None
        for attempt in range(server_error_retries + 1):
            try:
                response = client.responses.create(
                    model=response_model,
                    input=[{"role": "user", "content": content}],
                    tools=[tool],
                    tool_choice={"type": "image_generation"},
                    timeout=request_timeout_sec,
                )
                break
            except APIConnectionError as exc:
                last_error = exc
                should_retry = attempt < server_error_retries
            except APIStatusError as exc:
                last_error = exc
                should_retry = (
                    exc.status_code in {408, 409, 429, 500, 502, 503, 504}
                    and attempt < server_error_retries
                )
            if not should_retry:
                raise last_error

            sleep_sec = retry_backoff_sec * (retry_backoff_factor ** attempt)
            log.warning(
                "  请求失败，准备重试  [%s] 第 %d/%d 次，%.1f 秒后，原因：%s",
                scene_name, attempt + 1, server_error_retries, sleep_sec, last_error,
            )
            time.sleep(sleep_sec)

        image_outputs = [
            o for o in response.output
            if getattr(o, "type", None) == "image_generation_call"
        ]
        if not image_outputs:
            raise RuntimeError(f"未收到 image_generation_call，response={response}")

        for image_output in image_outputs:
            revised_prompt = getattr(image_output, "revised_prompt", None)
            if revised_prompt:
                log.info("  revised_prompt  [%s] %s", scene_name, revised_prompt)
            if getattr(image_output, "result", None):
                img_bytes = base64.b64decode(image_output.result)
                ext = output_format or "jpeg"
                out_path = scene_output_dir / f"{scene_name}_{i + 1}.{ext}"
                out_path.write_bytes(img_bytes)
                saved.append(out_path)
                log.info("  已保存  [%s] %s", scene_name, out_path)

    return saved


def write_report(
    results: dict[str, list[Path]],
    run_dir: Path,
    scenes: list[dict],
    ref_images: list[str],
    person_desc: str,
) -> Path:
    report_path = run_dir / "report.md"
    lines = [
        f"# 婚纱照生成报告\n",
        f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n",
        f"\n参考照片：{'、'.join(f'`{r}`' for r in ref_images)}\n",
        f"\n人物描述：{person_desc}\n",
    ]
    for scene in scenes:
        scene_name = scene["scene_name"]
        paths = results.get(scene_name, [])
        lines.append(f"\n## {scene_name}\n")
        if paths:
            for p in paths:
                rel = p.relative_to(run_dir)
                lines.append(f"![]({rel})\n")
        else:
            lines.append("_生成失败_\n")
    report_path.write_text("".join(lines), encoding="utf-8")
    return report_path


def main() -> None:
    if not os.getenv("OPENAI_API_KEY"):
        sys.exit("错误：未找到 OPENAI_API_KEY，请在 .env 中配置")

    client = OpenAI()
    run_dir = Path(CONFIG["output_dir"]) / datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)

    ref_images = CONFIG["ref_images"]
    for ref in ref_images:
        if not Path(ref).exists():
            raise FileNotFoundError(f"参考图不存在：{ref}")

    log.info("========== 婚纱照生成启动 ==========")
    log.info("参考照片：%s", ref_images)
    log.info("Responses 模型：%s", CONFIG["response_model"])
    log.info("图像模型：%s", CONFIG["image_model"])
    log.info("输出目录：%s", run_dir)

    log.info(">>> 提取人物外观描述...")
    try:
        person_desc = probe_persons(
            client,
            ref_images,
            CONFIG["response_model"],
            CONFIG["input_image_detail"],
            CONFIG["request_timeout_sec"],
        )
        preview = person_desc[:300] + ("..." if len(person_desc) > 300 else "")
        log.info(">>> 人物描述：%s", preview)
    except Exception as exc:
        log.warning(">>> 人物描述提取失败（%s），使用默认描述继续", exc)
        person_desc = "A young couple in their twenties."

    active = CONFIG.get("active_scenes") or []
    scenes = CONFIG["scenes"]
    if active:
        name_set = set(active)
        scenes = [s for s in scenes if s["scene_name"] in name_set]
        missing = name_set - {s["scene_name"] for s in scenes}
        if missing:
            log.warning("active_scenes 中找不到以下场景，已忽略：%s", missing)
    total = sum(s.get("count", CONFIG["count"]) for s in scenes)
    log.info("场景数：%d，预计出图：%d 张（含抽卡）", len(scenes), total)
    log.info("并发线程：%d", CONFIG["workers"])
    log.info("=====================================")

    scene_dirs: dict[str, Path] = {}
    for scene in scenes:
        scene_dir = run_dir / scene["scene_name"]
        scene_dir.mkdir(parents=True, exist_ok=True)
        scene_dirs[scene["scene_name"]] = scene_dir

    results: dict[str, list[Path]] = {}
    success_count = 0
    fail_count = 0

    with ThreadPoolExecutor(max_workers=CONFIG["workers"]) as executor:
        futures = {
            executor.submit(
                generate_scene,
                client,
                scene["scene_name"],
                scene["prompt"],
                ref_images,
                person_desc,
                CONFIG["extra_prompt"],
                scene.get("outfit_variations") or DRAW_VARIATIONS,
                scene.get("count", CONFIG["count"]),
                scene_dirs[scene["scene_name"]],
                CONFIG["response_model"],
                CONFIG["image_model"],
                CONFIG["input_fidelity"],
                CONFIG["input_image_detail"],
                CONFIG["background"],
                CONFIG["output_format"],
                CONFIG["quality"],
                scene.get("size", CONFIG["size"]),
                CONFIG["action"],
                CONFIG["moderation"],
                CONFIG["output_compression"],
                CONFIG["partial_images"],
                CONFIG["request_timeout_sec"],
                CONFIG["server_error_retries"],
                CONFIG["retry_backoff_sec"],
                CONFIG["retry_backoff_factor"],
            ): scene["scene_name"]
            for scene in scenes
        }

        for future in as_completed(futures):
            scene_name = futures[future]
            try:
                paths = future.result()
                results[scene_name] = paths
                success_count += len(paths)
                log.info("✓ 完成  [%s]  %d 张", scene_name, len(paths))
            except Exception as e:
                results[scene_name] = []
                fail_count += 1
                log.error("✗ 失败  [%s]  原因：%s", scene_name, e)

    report = write_report(results, run_dir, scenes, ref_images, person_desc)

    log.info("=====================================")
    log.info("全部完成  成功 %d 张  失败 %d 个场景", success_count, fail_count)
    log.info("输出目录：%s", run_dir)
    log.info("报告：%s", report)
    log.info("=====================================")


if __name__ == "__main__":
    main()
