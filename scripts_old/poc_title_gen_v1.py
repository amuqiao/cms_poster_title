"""
多语种海报标题生成 POC

功能：
    给定标题样式参考图，基于 OpenAI 图像生成模型，批量生成多个语种的标题图片。
    - 以参考图为风格依据，生成全新标题图
    - 支持多任务：每个任务包含 task_name、参考图、若干语种文案
    - 每个任务支持单张参考图或多张参考图
    - 支持抽卡：每个语种可生成 N 张，对比择优
    - 多线程并发：所有语种同时调用 API，缩短等待时间
    - 结果输出：
        - 运行根目录：output/<timestamp>/
        - 任务目录：output/<timestamp>/<task_name>/
        - 根目录生成汇总 report.md
        - 每个任务目录生成任务级 report.md

当前实现说明：
    - 使用 Responses API + image_generation tool
    - 顶层响应模型默认使用 gpt-5.4
    - 图像模型默认使用 gpt-image-2
    - gpt-image-2 当前不支持透明背景，因此默认不请求透明底
    - report 会在本次运行全部任务结束后统一写出，不是单任务完成时即时写入

配置方式：
    编辑脚本顶部的 CONFIG 字典，管理任务名、参考图路径、语种文案、抽卡数等参数，无需命令行参数。

任务配置示例：
    {
        "task_name": "340_When_Love_Walked_Away",
        "ref_images": [
            "./封面素材整理0421/340.When Love Walked Away/340-标题PNG/英语.png",
        ],
        "languages": [
            {"lang": "法语", "text": "Quand l'Amour s'en va"},
            {"lang": "韩语", "text": "사랑이 떠나갔을 때"},
        ],
    }

运行方式：
    # 首次或依赖变更后，先同步依赖
    uv sync

    # 常用：直接运行（自动激活 .venv）
    uv run poc_title_gen.py

    # 等价写法
    uv run python poc_title_gen.py

    # 手动激活虚拟环境后运行
    source .venv/bin/activate
    python poc_title_gen.py

    # 临时覆盖 .env 中的 Key
    OPENAI_API_KEY=sk-xxx uv run poc_title_gen.py

依赖 .env 文件中的 OPENAI_API_KEY。
每次运行结果保存到 output/<timestamp>/ 目录。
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
# CONFIG：在此处管理所有任务参数
# =============================================================================
CONFIG = {
    # -------------------------------------------------------------------------
    # 任务配置
    # 每个任务对应参考图 + 若干语种文案
    # - task_name: 任务名，必填，作为输出子目录名
    # - ref_image: 单张参考图（兼容旧配置）
    # - ref_images: 多张参考图（推荐）
    # - languages: 目标语种列表；每项包含 lang / text
    # -------------------------------------------------------------------------
    "tasks": [
        {
            "task_name": "Silent_Heart_Stolen_Love",
            "ref_images": [
                "./封面素材整理0421/Silent_Heart_Stolen_Love.png",
            ],
            "layout_hint": "标题贴回海报时可占据较宽横向区域，优先单行；仅当单行明显过长时再换成两行。",
            "languages": [
                {"lang": "阿拉伯语", "text": "قلب صامت\nوحب مسروق"},
                {"lang": "土耳其", "text": "SESSİZ BİR KALP,\nÇALINMIŞ BİR AŞK"},
                {"lang": "波兰", "text": "Milczące serce, skradziona miłość"},
                {"lang": "韩语", "text": "햇살 품은 너에게"},
                {"lang": "俄语", "text": "Молчаливое сердце,\nукраденная любовь"},
                {"lang": "越南", "text": "Anh mang vầng dương đến ôm em"},
                {"lang": "罗马尼亚", "text": "Inimă tăcută, iubire furată"},
                {"lang": "法语", "text": "Cœur Muet, Amour Dérobé"},
                {"lang": "葡语", "text": "Coração Calado, Amor Roubado"},
                {"lang": "日语", "text": "声なき君に、灼熱の愛を"},
                {"lang": "繁体", "text": "無聲之戀：守護者的驕陽"},
            ],
        },
        {
            "task_name": "True_Heiress_Never_Lies",
            "ref_images": [
                "./封面素材整理0421/True_Heiress_Never_Lies.png",
            ],
            "languages": [
                {"lang": "西语", "text": "¡La verdadera heredera nunca miente!"},
                {"lang": "葡语", "text": "A verdadeira herdeira nunca mente!"},
                {"lang": "印尼", "text": "Rahasia Putri yang Terlupakan"},
                {"lang": "泰语", "text": "ทายาทตัวจริง\nไม่เคยโกหก"},
                {"lang": "德语", "text": "Die wahre Erbin\nlügt nie!"},
                {"lang": "法语", "text": "La Vraie Héritière ne Ment Jamais !"},
                {"lang": "韩语", "text": "진짜 상속녀는 거짓말을 하지 않는다!"},
                {"lang": "日语", "text": "令嬢は嘘をつかない"},
                {"lang": "阿拉伯语", "text": "الوريثة الحقيقية \nلا تكذب أبدًا"},
                {"lang": "波兰", "text": "Prawdziwa dziedziczka nie kłamie"},
                {"lang": "俄语", "text": "Настоящая наследница никогда не лжет!"},
                {"lang": "罗马尼亚", "text": "Adevărata moștenitoare nu minte niciodată!"},
                {"lang": "捷克", "text": "Pravá dědička nikdy nelže!"},
                {"lang": "保加利亚", "text": "Истинската наследница не лъже"},
            ],
        },
        # {
        #     "task_name": "When_Love_Walked_Away",
        #     "ref_images": [
        #         "./封面素材整理0421/340.When Love Walked Away/340-标题PNG/英语.png"
        #     ],
        #     "layout_hint": "标题贴回海报时为横向标题区，优先保持单行；仅当单行明显过长且视觉上过于拥挤时才允许换成两行。",
        #     "languages": [
        #         {"lang": "西语", "text": "Cuando el amor se alejó"},
        #         {"lang": "葡语", "text": "Quando o amor foi embora"},
        #         {"lang": "印尼", "text": "Saat Cinta Berjalan Pergi"},
        #         {"lang": "泰语", "text": "เมื่อรักจากไป"},
        #         {"lang": "德语", "text": "Als die Liebe fortging"},
        #         {"lang": "法语", "text": "Quand l'Amour s'en va"},
        #         {"lang": "韩语", "text": "사랑이 떠나갔을 때"},
        #         {"lang": "日语", "text": "愛が終わりを告げたとき"},
        #         {"lang": "波兰", "text": "Gdy miłość odeszła"},
        #         {"lang": "意大利", "text": "Quando l'amore ti volta le spalle"},
        #         {"lang": "俄语", "text": "Когда любовь ушла"},
        #         {"lang": "罗马尼亚", "text": "Când iubirea a dispărut"},
        #         {"lang": "阿拉伯语", "text": "حين مضى الحب"},
        #         {"lang": "捷克", "text": "Když láska odešla"},
        #         {"lang": "保加利亚", "text": "Когато любовта си отиде"},
        #     ],
        # },
    ],

    # -------------------------------------------------------------------------
    # 出图配置
    # -------------------------------------------------------------------------

    # 每个语种生成几张（抽卡数）
    # 可选：>= 1
    "count": 1,

    # 额外风格约束，追加到 prompt 末尾；留空则不追加
    # 用于放可频繁调整的软约束，不建议塞过长描述
    "extra_prompt": (
        "高清、仅标题、透明背景。输出 PNG 透明图，除文字本体及其必要描边外，其余区域必须完全透明。"
        "要重点学习参考图中文字本体的设计语言：字形气质、粗细反差、做旧纹理、材质感、边缘处理、颜色关系与戏剧张力。"
        "不要白底、黑底、彩底、渐变底，不要任何背景纹理。"
        "严禁出现文字背板、刷痕底、墨迹底、色块底、横条底、徽章、banner、title lockup 底托。"
        "如果参考图存在深色底板或阴影，只学习它对文字的配色与质感启发，不要保留其外轮廓，也不要生成独立阴影层。"
        "不要投影、外发光、边缘阴影、拖尾阴影、地面阴影、环境阴影、颜色光晕或轮廓外扩色带。"
        "标题边缘干净利落，不要柔边，不要模糊。"
    ),

    # 布局提示：
    #   用于告诉模型标题贴回海报时的大致占位逻辑，辅助判断是否需要换行。
    #   可在单个 task 中用 layout_hint 覆盖。
    "default_layout_hint": "默认按横向标题区处理，优先单行；只有当单行明显过长且会导致画面拥挤时才允许换成两行。",

    # 允许的最大行数
    #   当前阶段默认最多 2 行，避免模型自由拆成多行。
    "max_lines": 2,

    # 并发线程数（跨所有任务的语种并发）
    # 可选：>= 1
    # 建议：
    # - 日常稳定优先：1
    # - 批量冲量：2-4
    # - 若 500/502 较多，优先降到 1-2
    "workers": 4,

    # 输出根目录
    "output_dir": "./output",

    # -------------------------------------------------------------------------
    # 模型配置
    # -------------------------------------------------------------------------

    # Responses API 顶层模型。
    # 这是“驱动工具调用”的主模型，不是最终出图模型。
    # 可选：gpt-5.4 / gpt-5.4-mini / gpt-5
    "response_model": "gpt-5.4",

    # 实际出图模型（tools[].model）
    # 可选：
    # - gpt-image-2
    # - gpt-image-2-2026-04-21
    # - gpt-image-1.5
    # - gpt-image-1
    # - gpt-image-1-mini
    # - chatgpt-image-latest
    "image_model": "gpt-image-2",

    # -------------------------------------------------------------------------
    # 图像工具参数（tools[].*）
    # 注意：不同 image_model 对参数支持不完全一致。
    # 如果切模型后报 400，先检查是否传了该模型不支持的参数。
    # -------------------------------------------------------------------------

    # input_fidelity:
    #   可选：None / "low" / "high"
    #   作用：增强对参考图细节/风格的贴合度
    #   注意：gpt-image-2 当前不支持；更适合 gpt-image-1 / gpt-image-1.5
    "input_fidelity": None,

    # input_image_detail:
    #   可选："low" / "high" / "auto" / "original"
    #   作用：控制传给 Responses API 的参考图细节级别
    #   建议：
    #   - 稳定优先：auto
    #   - 更省资源：low
    #   - 强调参考细节：high
    #   已知成功版本使用 high
    "input_image_detail": "high",

    # background:
    #   可选："auto" / "opaque" / "transparent"
    #   作用：控制输出背景类型
    #   注意：gpt-image-2 当前不支持 transparent；若强要透明底，继续靠 prompt 强调
    "background": "auto",

    # output_format:
    #   可选："png" / "jpeg" / "webp"
    #   建议：
    #   - 需要后续抠图/贴图：png
    #   - 更小体积：webp / jpeg
    "output_format": "png",

    # quality:
    #   可选："low" / "medium" / "high" / "auto"
    #   影响：质量、耗时、成本、服务端负载
    #   建议：
    #   - 批量探索：medium
    #   - 追求速度/稳定：medium
    #   - 最终精修：high
    "quality": "high",

    # size:
    #   可选："auto" / "1024x1024" / "1024x1536" / "1536x1024"
    #   建议：
    #   - 不确定时：auto
    #   - 横版标题偏多：1536x1024
    #   - 竖版标题偏多：1024x1536
    "size": "auto",

    # action:
    #   可选："auto" / "generate" / "edit"
    #   需要“参考风格但不要复刻原图结构”时优先用 auto
    "action": "edit",

    # moderation:
    #   可选：None / "auto" / "low"
    #   一般保持 None 或 "auto"
    "moderation": None,

    # output_compression:
    #   可选：None / 0-100
    #   仅对 jpeg / webp 更有意义；png 一般保持 None
    "output_compression": None,

    # partial_images:
    #   可选：None / 0-3
    #   仅流式生成时更有意义；当前脚本未使用 stream，因此保持 None
    "partial_images": None,

    # -------------------------------------------------------------------------
    # 请求稳定性参数
    # -------------------------------------------------------------------------

    # 单次请求超时秒数
    # 可选：正数；生成慢时可适当调大
    "request_timeout_sec": 180,

    # 额外重试次数（SDK 自身也会做一部分重试）
    # 可选：>= 0
    "server_error_retries": 3,

    # 首次重试等待秒数
    # 可选：>= 0
    "retry_backoff_sec": 2.0,

    # 重试退避倍数
    # 实际等待时间约为：retry_backoff_sec * retry_backoff_factor ** attempt
    # 可选：>= 1
    "retry_backoff_factor": 2.0,
}
# =============================================================================

PROMPT_TEMPLATE = """\
Generate a high-resolution standalone title graphic as a transparent PNG.

== STYLE (extracted from reference image — follow precisely) ==
{locked_style_desc}

== TEXT ==
Exact text to render: {target_text}
Language: {language}
Render the text EXACTLY as shown above. Do not change, add, omit, or misspell any character.

== LAYOUT ==
Placement context: {layout_hint}
Line breaks: {linebreak_instruction}
Maximum lines allowed: {max_lines}

== TECHNICAL REQUIREMENTS ==
- Transparent background: all pixels outside the text body and any essential stroke must be fully transparent
- No background color, gradient, canvas, or texture outside the letterforms
- No drop shadow, outer glow, halo, blur, or soft edge of any kind
- No backing plate, brush stroke, banner, badge, ink splash, or any non-text carrier element
- Centered composition, complete and uncropped
- Output ready as an isolated title layer for poster compositing
{extra_prompt}\
"""

STYLE_PROBE_PROMPT = """\
Analyze this title image and output a single dense English paragraph describing its visual design style \
for use in an image generation prompt. Be precise and generative.

Cover all of the following:
- Letter dimensionality: flat / embossed / 3D beveled / carved / extruded
- Material and texture: metal / stone / glass / painted / printed; surface texture details inside letterforms
- Lighting: direction, highlight placement, shadow depth and softness, color temperature
- Color palette: primary text fill color, outline or stroke color, contrast relationship, any gradients
- Special effects: particles, debris, cracks, distress, glow, haze, scattering
- Typography mood: serif character, stroke weight contrast, condensed or expanded feel, decorative details
- Overall cinematic style: the kind of movie or poster this title belongs to

Output ONLY the style description paragraph — no headers, no preamble, no explanation.\
"""


def get_ref_image_paths(task: dict) -> list[str]:
    ref_images = task.get("ref_images")
    if ref_images:
        return list(ref_images)

    ref_image = task.get("ref_image")
    if ref_image:
        return [ref_image]

    raise ValueError("任务缺少 ref_image 或 ref_images 配置")


def get_task_name(task: dict) -> str:
    task_name = str(task.get("task_name", "")).strip()
    if not task_name:
        raise ValueError("每个任务都必须配置非空的 task_name")
    return task_name


def encode_image_as_data_url(image_path: str) -> str:
    mime_type, _ = mimetypes.guess_type(image_path)
    if mime_type is None:
        mime_type = "application/octet-stream"

    image_bytes = Path(image_path).read_bytes()
    image_base64 = base64.b64encode(image_bytes).decode("utf-8")
    return f"data:{mime_type};base64,{image_base64}"


def get_layout_hint(task: dict) -> str:
    layout_hint = str(task.get("layout_hint", "")).strip()
    if layout_hint:
        return layout_hint
    return str(CONFIG["default_layout_hint"]).strip()


def auto_linebreak(text: str, lang: str) -> str:
    """Pre-insert \\n for titles that are too long for a single line.

    Thresholds (conservative — only wrap when clearly needed):
    - CJK scripts: > 9 characters
    - Other scripts: >= 5 words or > 26 characters
    """
    if "\n" in text:
        return text  # already has explicit breaks

    cjk_langs = {"日语", "韩语", "繁体", "中文"}

    if lang in cjk_langs:
        if len(text.replace(" ", "")) <= 9:
            return text
        mid = len(text) // 2
        return text[:mid] + "\n" + text[mid:]
    else:
        words = text.split()
        if len(words) < 5 and len(text) <= 26:
            return text
        if len(words) < 2:
            return text
        # Split at word boundary closest to the character midpoint
        mid_char = len(text) // 2
        pos = 0
        best_split = max(1, len(words) // 2)
        best_dist = float("inf")
        for i, word in enumerate(words[:-1]):
            pos += len(word) + 1
            dist = abs(pos - mid_char)
            if dist < best_dist:
                best_dist = dist
                best_split = i + 1
        return " ".join(words[:best_split]) + "\n" + " ".join(words[best_split:])


def probe_style(
    client: OpenAI,
    ref_image_paths: list[str],
    response_model: str,
    input_image_detail: str,
    request_timeout_sec: float,
) -> str:
    """One-shot vision call to extract a locked style description from reference image(s).

    Called once per task. The result is injected into every language's generation prompt,
    so the model interprets the reference image style only once instead of re-deriving it
    per language call.
    """
    content: list[dict] = []
    for path in ref_image_paths:
        content.append({
            "type": "input_image",
            "image_url": encode_image_as_data_url(path),
            "detail": input_image_detail,
        })
    content.append({"type": "input_text", "text": STYLE_PROBE_PROMPT})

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
    raise RuntimeError(f"probe_style 未返回文本，response={response}")


def generate_language(
    client: OpenAI,
    task_name: str,
    ref_image_paths: list[str],
    lang: str,
    text: str,
    layout_hint: str,
    locked_style_desc: str,
    extra_prompt: str,
    max_lines: int,
    count: int,
    task_output_dir: Path,
    response_model: str,
    image_model: str,
    input_fidelity: str,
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
    processed_text = auto_linebreak(text, lang)
    linebreak_instruction = (
        "The text already contains line breaks (\\n) indicating where to wrap — follow them exactly."
        if "\n" in processed_text
        else "Prefer a single horizontal line; only wrap if the title is clearly too long for one line."
    )
    prompt = PROMPT_TEMPLATE.format(
        locked_style_desc=locked_style_desc,
        target_text=processed_text,
        language=lang,
        layout_hint=layout_hint,
        linebreak_instruction=linebreak_instruction,
        extra_prompt=extra_prompt,
        max_lines=max_lines,
    )

    lb_display = processed_text.replace("\n", " / ")
    log.info("开始生成  [%s] %s  →  %s  共 %d 张", lang, text, lb_display, count)

    saved: list[Path] = []
    for i in range(count):
        log.info("  调用 API  [%s/%s] 第 %d/%d 张", task_name, lang, i + 1, count)
        content = [{"type": "input_text", "text": prompt}]
        for ref_image_path in ref_image_paths:
            content.append(
                {
                    "type": "input_image",
                    "image_url": encode_image_as_data_url(ref_image_path),
                    "detail": input_image_detail,
                }
            )

        tool = {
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
                should_retry = exc.status_code in {408, 409, 429, 500, 502, 503, 504} and attempt < server_error_retries
            if not should_retry:
                raise last_error

            sleep_sec = retry_backoff_sec * (retry_backoff_factor ** attempt)
            log.warning(
                "  请求失败，准备重试  [%s/%s] 第 %d/%d 次，%.1f 秒后继续，原因：%s",
                task_name,
                lang,
                attempt + 1,
                server_error_retries,
                sleep_sec,
                last_error,
            )
            time.sleep(sleep_sec)

        image_outputs = [
            output for output in response.output if getattr(output, "type", None) == "image_generation_call"
        ]
        if not image_outputs:
            raise RuntimeError(f"未收到 image_generation_call，response={response}")

        for image_output in image_outputs:
            revised_prompt = getattr(image_output, "revised_prompt", None)
            if revised_prompt:
                log.info("  revised_prompt  [%s/%s] %s", task_name, lang, revised_prompt)
            if getattr(image_output, "result", None):
                img_bytes = base64.b64decode(image_output.result)
                ext = output_format or "png"
                out_path = task_output_dir / f"{lang}_{i + 1}_{image_model}.{ext}"
                out_path.write_bytes(img_bytes)
                saved.append(out_path)
                log.info("  已保存  [%s] %s", lang, out_path)

    return saved


def write_task_report(
    task: dict,
    results: dict[str, list[Path]],
    run_dir: Path,
    task_dir: Path,
) -> Path:
    report_path = task_dir / "report.md"
    task_name = get_task_name(task)
    refs = get_ref_image_paths(task)

    lines = [
        f"# 任务报告：{task_name}\n",
        f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n",
        f"\n参考图：{'、'.join(f'`{ref}`' for ref in refs)}\n",
    ]

    for entry in task["languages"]:
        lang = entry["lang"]
        text = entry["text"]
        paths = results.get(f"{task_name}|{lang}|{text}", [])
        lines.append(f"\n## {lang}：{text}\n")
        if paths:
            for p in paths:
                rel = p.relative_to(task_dir)
                lines.append(f"![]({rel})\n")
        else:
            lines.append("_生成失败_\n")

    report_path.write_text("".join(lines), encoding="utf-8")
    return report_path


def write_report(
    results: dict[str, list[Path]],
    run_dir: Path,
    tasks_summary: list[dict],
) -> Path:
    report_path = run_dir / "report.md"
    lines = [f"# 生成报告\n", f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"]

    for task in tasks_summary:
        task_name = get_task_name(task)
        refs = get_ref_image_paths(task)
        task_dir = run_dir / task_name
        ref_label = "、".join(f"`{ref}`" for ref in refs)
        lines.append(f"\n## 任务：{task_name}\n")
        lines.append(f"\n参考图：{ref_label}\n")
        lines.append(f"\n任务目录：`{task_dir.relative_to(run_dir)}`\n")
        for entry in task["languages"]:
            lang = entry["lang"]
            text = entry["text"]
            paths = results.get(f"{task_name}|{lang}|{text}", [])
            lines.append(f"\n### {lang}：{text}\n")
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

    client = OpenAI()  # 自动读取环境变量 OPENAI_API_KEY

    run_dir = Path(CONFIG["output_dir"]) / datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)

    log.info("========== 任务启动 ==========")
    log.info("Responses 模型：%s", CONFIG["response_model"])
    log.info("图像模型：%s", CONFIG["image_model"])
    log.info(
        "图像参数：input_fidelity=%s, input_image_detail=%s, background=%s, output_format=%s, quality=%s, size=%s, action=%s, moderation=%s, output_compression=%s, partial_images=%s",
        CONFIG["input_fidelity"],
        CONFIG["input_image_detail"],
        CONFIG["background"],
        CONFIG["output_format"],
        CONFIG["quality"],
        CONFIG["size"],
        CONFIG["action"],
        CONFIG["moderation"],
        CONFIG["output_compression"],
        CONFIG["partial_images"],
    )
    log.info(
        "稳定性参数：timeout=%ss, server_error_retries=%s, backoff=%s, factor=%s",
        CONFIG["request_timeout_sec"],
        CONFIG["server_error_retries"],
        CONFIG["retry_backoff_sec"],
        CONFIG["retry_backoff_factor"],
    )
    log.info("输出目录：%s", run_dir)
    log.info("布局约束：默认最多 %d 行", CONFIG["max_lines"])

    # 展开所有 (task_name, ref_images, lang, text, layout_hint, locked_style_desc, task_output_dir) 任务对
    # probe_style 在此处按任务串行执行（每任务一次），生成调用并发展开
    job_list: list[tuple[str, list[str], str, str, str, str, Path]] = []
    seen_task_names: set[str] = set()
    for task in CONFIG["tasks"]:
        task_name = get_task_name(task)
        if task_name in seen_task_names:
            raise ValueError(f"task_name 重复：{task_name}")
        seen_task_names.add(task_name)

        ref_images = get_ref_image_paths(task)
        layout_hint = get_layout_hint(task)
        for ref in ref_images:
            if not Path(ref).exists():
                raise FileNotFoundError(f"参考图不存在：{ref}")

        task_output_dir = run_dir / task_name
        task_output_dir.mkdir(parents=True, exist_ok=True)

        # 优先使用任务中手动指定的 style_desc，否则自动提取
        manual_style = str(task.get("style_desc", "")).strip()
        if manual_style:
            locked_style_desc = manual_style
            log.info(">>> [%s] 使用手动风格描述", task_name)
        else:
            log.info(">>> [%s] 提取风格描述（参考图：%s）", task_name, ref_images)
            try:
                locked_style_desc = probe_style(
                    client,
                    ref_images,
                    CONFIG["response_model"],
                    CONFIG["input_image_detail"],
                    CONFIG["request_timeout_sec"],
                )
                preview = locked_style_desc[:300] + ("..." if len(locked_style_desc) > 300 else "")
                log.info(">>> [%s] 风格描述：%s", task_name, preview)
            except Exception as exc:
                log.warning(">>> [%s] 风格描述提取失败（%s），将使用空描述继续", task_name, exc)
                locked_style_desc = ""

        for entry in task["languages"]:
            job_list.append((
                task_name, ref_images, entry["lang"], entry["text"],
                layout_hint, locked_style_desc, task_output_dir,
            ))

    total_images = len(job_list) * CONFIG["count"]
    log.info("任务数：%d 个语种 × %d 张 = %d 张", len(job_list), CONFIG["count"], total_images)
    log.info("并发线程：%d", CONFIG["workers"])
    log.info("==============================")

    results: dict[str, list[Path]] = {}
    success_count = 0
    fail_count = 0

    with ThreadPoolExecutor(max_workers=CONFIG["workers"]) as executor:
        futures = {
            executor.submit(
                generate_language,
                client,
                task_name,
                ref_images,
                lang,
                text,
                layout_hint,
                locked_style_desc,
                CONFIG["extra_prompt"],
                CONFIG["max_lines"],
                CONFIG["count"],
                task_output_dir,
                CONFIG["response_model"],
                CONFIG["image_model"],
                CONFIG["input_fidelity"],
                CONFIG["input_image_detail"],
                CONFIG["background"],
                CONFIG["output_format"],
                CONFIG["quality"],
                CONFIG["size"],
                CONFIG["action"],
                CONFIG["moderation"],
                CONFIG["output_compression"],
                CONFIG["partial_images"],
                CONFIG["request_timeout_sec"],
                CONFIG["server_error_retries"],
                CONFIG["retry_backoff_sec"],
                CONFIG["retry_backoff_factor"],
            ): (task_name, lang, text)
            for task_name, ref_images, lang, text, layout_hint, locked_style_desc, task_output_dir in job_list
        }

        for future in as_completed(futures):
            task_name, lang, text = futures[future]
            key = f"{task_name}|{lang}|{text}"
            try:
                paths = future.result()
                results[key] = paths
                success_count += len(paths)
                log.info("✓ 完成  [%s/%s] %s  %d 张", task_name, lang, text, len(paths))
            except Exception as e:
                results[key] = []
                fail_count += 1
                log.error("✗ 失败  [%s/%s] %s  原因：%s", task_name, lang, text, e)

    for task in CONFIG["tasks"]:
        task_name = get_task_name(task)
        write_task_report(task, results, run_dir, run_dir / task_name)

    report = write_report(results, run_dir, CONFIG["tasks"])

    log.info("==============================")
    log.info("全部完成  成功 %d 张  失败 %d 个语种", success_count, fail_count)
    log.info("输出目录：%s", run_dir)
    log.info("报告：%s", report)
    log.info("==============================")


if __name__ == "__main__":
    main()
