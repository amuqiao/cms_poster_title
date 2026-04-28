"""
标题图片批量生成工具（Responses API）

功能：
    - 给定标题参考图，自动提取字形风格描述，批量生成多语种标题图片
    - 风格探针：只分析字形本身（材质、光效、纹理），排除背景和衬板
    - 背景策略：chroma_key_color 控制纯色底（推荐绿底便于后期抠图）或 prompt 引导透明
    - 多语种 × 多次抽卡，并发执行
    - revised_prompt 有则打印至日志

依赖：
    输入文件：
        cfg.tasks[].ref_images    本地图片路径，如 ./data/封面素材整理0421/英语.png
    Python 依赖：
        openai>=1.30.0（见 pyproject.toml）
        python-dotenv>=1.0.0（见 pyproject.toml）

配置方式：
    编辑脚本顶部 cfg = Config(...)，无需命令行参数。

输出：
    data/poc_title_gen/<YYYYMMDD_HHMMSS>/
    ├── summary_run.log     ← log_to_file=True 时生成
    ├── summary_report.md   ← write_report=True 时生成
    └── <task_name>/
        ├── run.log         ← 任务日志：实时写入，含探针结果和每 job 状态
        ├── report.md       ← 任务报告（完成后生成）
        └── {lang}_d{didx:02d}_01_{image_model}.{ext}

运行方式：
    uv run scripts/poc_title_gen.py
    uv run scripts/poc_title_gen.py --help
    uv run scripts/poc_title_gen.py --dry-run
"""

import base64
import logging
import math
import mimetypes
import os
import re
import sys
import threading
import time
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from openai import APIConnectionError, APIStatusError, OpenAI

load_dotenv()
PROJECT_ROOT = Path(__file__).resolve().parent.parent  # scripts/ 的上级 = 项目根目录

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


# ── Config ────────────────────────────────────────────────────────────────────

@dataclass(kw_only=True)
class Config:
    # ── 1. 任务（每次运行必改）────────────────────────────────────────────────
    tasks: list["Task"] = field(default_factory=list)
    output_dir: str = str(PROJECT_ROOT / "data")  # 自动指向项目根 data/，无需硬编码

    # ── 2. 渲染参数（必填，每次运行的核心决策）───────────────────────────────
    size: str
    # 可选："1024x1024" | "1536x1024" | "1024x1536" | "auto"

    quality: str
    # 可选："low" | "medium" | "high" | "auto"

    background: str
    # 可选："auto" | "opaque" | "transparent"
    # ⚠ 与 chroma_key_color 联动，见 cfg 实例 §2 注释

    output_format: str
    # 可选："png" | "webp" | "jpeg"

    # ── 3. 运行参数（有合理默认值，通常不改）─────────────────────────────────
    workers: int = 4                    # 并发线程数，建议 2–8，不超过 10
    request_timeout_sec: float = 300.0  # 单次超时（秒），含 LM 调用，建议 ≥180
    server_error_retries: int = 0       # 可重试失败重试次数；0=失败直接报错
    retry_backoff_sec: float = 2.0      # 首次重试等待秒数
    retry_backoff_factor: float = 2.0   # 退避倍数；第 n 次 = backoff_sec × factor^(n-1)
    log_to_file: bool = True   # False：只输出终端日志，不写 summary_run.log / run.log
    write_report: bool = True  # False：跳过写出 summary_report.md / report.md
    input_image_detail: str = "high"    # 参考图细节级别："low" | "high" | "auto"
    input_fidelity: str | None = None   # 仅 gpt-image-1/1.5 支持；gpt-image-2 留 None
    moderation: str | None = None       # 内容审核；None=不传，"auto"=开启
    # 标题生成专属
    chroma_key_color: str | None = "#00FF00"
    # None  → prompt 引导透明背景（gpt-image-2 效果有限）
    # "#00FF00" → 生成纯绿底，配合 bg_remove.py chroma_key 方法抠图（推荐）
    extra_prompt: str = ""              # 追加到 PROMPT_TEMPLATE 末尾的软约束
    max_lines: int = 2                  # 标题最多允许的行数
    default_layout_hint: str = (        # task.layout_hint 为空时的兜底说明
        "标题为横向标题区。先评估该语言文案的视觉宽度：字符紧凑的语种（日语、泰语、韩语等）"
        "或文案明显短小时，必须单行渲染。字符偏多的语种若单行明显拥挤，"
        "只允许在语法自然边界换一次行（主语短语后、介词或连词前），绝不在词中间截断，最多两行。"
    )

    # ── 4. API 凭证（配置一次，通常不改）─────────────────────────────────────
    api_key: str = ""                   # 留空则走 OPENAI_API_KEY 环境变量
    response_model: str = "gpt-4o"     # 外层语言模型；可选 gpt-4o / gpt-4.1 / gpt-4o-mini
    image_model: str = "gpt-image-2"
    # 可选："gpt-image-2" | "gpt-image-1.5" | "gpt-image-1"
    # gpt-image-2   → input_fidelity 不支持（传了会 400）；background=transparent 需 Tier 3+
    # gpt-image-1.5 → input_fidelity 支持 "low"/"high"；background=transparent 正常可用
    # gpt-image-1   → 同 gpt-image-1.5

    def __post_init__(self) -> None:
        assert 1 <= self.workers <= 10, "workers 必须在 1–10 之间"
        assert self.request_timeout_sec > 0, "request_timeout_sec 必须大于 0"
        assert self.server_error_retries >= 0


# ── Language / Task ───────────────────────────────────────────────────────────

@dataclass
class Language:
    lang: str    # 语种名，用于目录和文件命名
    text: str    # 要渲染的目标文案


@dataclass
class Task:
    task_name: str                                           # 任务名，用于目录名，禁止含路径分隔符
    draws_per_prompt: int                                    # 每语种抽卡数，必须显式填写
    ref_images: list[str] = field(default_factory=list)     # 风格参考图路径或 URL
    languages: list[Language] = field(default_factory=list) # 语种列表
    layout_hint: str = ""                                   # 留空走 cfg.default_layout_hint
    style_desc: str = ""                                    # 留空则自动 probe_style；手动填写跳过探针


# ── Job / Result ──────────────────────────────────────────────────────────────

@dataclass
class Job:
    key: str                # "{task_name}|{lang}_d{didx:02d}"，唯一标识
    task_name: str
    lang: str               # 语种名，用于报告分组
    text: str               # 原始文案，用于报告展示
    draw_idx: int           # 抽卡序号（从 1 开始）
    prompt: str             # 完整 prompt，由 build_job_list 构建
    ref_images: list[str]
    task_output_dir: Path


@dataclass
class Result:
    job: Job
    saved_paths: list[Path]     # 空列表表示此 job 失败
    error: Exception | None = None


# ── cfg 实例 ──────────────────────────────────────────────────────────────────

cfg = Config(
    # ── 1. 任务（每次运行必改）────────────────────────────────────────────────
    tasks=[
        Task(
            task_name="Silent_Heart_Stolen_Love",
            draws_per_prompt=1,
            ref_images=[
                "./data/封面素材整理0421/Silent_Heart_Stolen_Love.png",
            ],
            layout_hint=(
                "标题贴回海报时为横向标题区。文字必须大号，充满画幅宽度的85%–95%，字号应尽量放大。\n"
                "行数决策规则：\n"
                "① 日语、韩语、泰语、阿拉伯语——优先单行，文案视觉极宽时才允许两行。\n"
                "② 拉丁/西里尔字母语种——字符数 ≤ 18 用单行；19–32 字符评估视觉宽度，"
                "单行若自然舒展则保持单行，若明显拥挤则在语法自然断点换一次行；"
                "> 32 字符必须换行。\n"
                "③ 换行只允许在：连词前、介词前、主语短语结束后——绝不在词中间截断。\n"
                "④ 换行后两行字符量尽量均衡，避免悬殊一长一短。"
            ),
            languages=[
                Language(lang="阿拉伯语", text="قلب صامت\nوحب مسروق"),
                Language(lang="土耳其",   text="SESSİZ BİR KALP,\nÇALINMIŞ BİR AŞK"),
                Language(lang="波兰",     text="Milczące serce, skradziona miłość"),
                Language(lang="韩语",     text="햇살 품은 너에게"),
                Language(lang="俄语",     text="Молчаливое сердце,\nукраденная любовь"),
                Language(lang="越南",     text="Anh mang vầng dương đến ôm em"),
                Language(lang="罗马尼亚", text="Inimă tăcută, iubire furată"),
                Language(lang="法语",     text="Cœur Muet, Amour Dérobé"),
                Language(lang="葡语",     text="Coração Calado, Amor Roubado"),
                Language(lang="日语",     text="声なき君に、灼熱の愛を"),
                Language(lang="繁体",     text="無聲之戀：守護者的驕陽"),
            ],
        ),
        Task(
            task_name="True_Heiress_Never_Lies",
            draws_per_prompt=1,
            ref_images=[
                "./data/封面素材整理0421/True_Heiress_Never_Lies.png",
            ],
            layout_hint=(
                "标题贴回海报时为横向标题区。文字必须大号，充满画幅宽度的85%–95%，字号应尽量放大。\n"
                "行数决策规则：\n"
                "① 日语、韩语、泰语、阿拉伯语——优先单行，文案视觉极宽时才允许两行。\n"
                "② 拉丁/西里尔字母语种——字符数 ≤ 18 用单行；19–32 字符评估视觉宽度，"
                "单行若自然舒展则保持单行，若明显拥挤则在语法自然断点换一次行；"
                "> 32 字符必须换行。\n"
                "③ 换行只允许在：连词前、介词前、主语短语结束后——绝不在词中间截断。\n"
                "④ 换行后两行字符量尽量均衡，避免悬殊一长一短。"
            ),
            languages=[
                Language(lang="西语",     text="¡La verdadera heredera nunca miente!"),
                Language(lang="葡语",     text="A verdadeira herdeira nunca mente!"),
                Language(lang="印尼",     text="Rahasia Putri yang Terlupakan"),
                Language(lang="泰语",     text="ทายาทตัวจริง\nไม่เคยโกหก"),
                Language(lang="德语",     text="Die wahre Erbin\nlügt nie!"),
                Language(lang="法语",     text="La Vraie Héritière ne Ment Jamais !"),
                Language(lang="韩语",     text="진짜 상속녀는 거짓말을 하지 않는다!"),
                Language(lang="日语",     text="令嬢は嘘をつかない"),
                Language(lang="阿拉伯语", text="الوريثة الحقيقية \nلا تكذب أبدًا"),
                Language(lang="波兰",     text="Prawdziwa dziedziczka nie kłamie"),
                Language(lang="俄语",     text="Настоящая наследница никогда не лжет!"),
                Language(lang="罗马尼亚", text="Adevărata moștenitoare nu minte niciodată!"),
                Language(lang="捷克",     text="Pravá dědička nikdy nelže!"),
                Language(lang="保加利亚", text="Истинската наследница не лъже"),
            ],
        ),
        Task(
            task_name="When_Love_Walked_Away",
            draws_per_prompt=1,
            ref_images=[
                "./data/封面素材整理0421/340.When Love Walked Away/340-标题PNG/英语.png",
            ],
            # layout_hint=(
            #     "标题贴回海报时为横向标题区，渲染前先按以下规则决定行数：\n"
            #     "① 单行优先原则：所有语种默认尝试单行渲染。\n"
            #     "② 强制单行语种：日语、韩语、泰语、阿拉伯语、中文——"
            #     "无论文案长短，始终单行，禁止换行。\n"
            #     "③ 允许换行语种：拉丁/西里尔字母语种（西语、葡语、印尼、德语、法语、"
            #     "波兰、意大利、俄语、罗马尼亚、捷克、保加利亚等），"
            #     "仅当单行字符数 > 22 时，才允许在语法自然边界换一次行；"
            #     "自然边界优先级：连词前 > 介词前 > 动词短语前，"
            #     "确保每行视觉长度尽量均衡，严禁在词中间截断；最多两行。\n"
            #     "④ RTL 语言（阿拉伯语、希伯来语）：单行，文字方向保持从右到左，"
            #     "容器对齐方式设为右对齐。\n"
            #     "⑤ 字号自适应：若强制单行后文案仍超出容器宽度，"
            #     "缩小字号至适配，而非换行。"
            # ),
            layout_hint=(
                "标题贴回海报时为横向标题区。文字必须大号，充满画幅宽度的85%–95%，字号应尽量放大。\n"
                "行数决策规则：\n"
                "① 日语、韩语、泰语、阿拉伯语——优先单行，文案视觉极宽时才允许两行。\n"
                "② 拉丁/西里尔字母语种——字符数 ≤ 18 用单行；19–32 字符评估视觉宽度，"
                "单行若自然舒展则保持单行，若明显拥挤则在语法自然断点换一次行；"
                "> 32 字符必须换行。\n"
                "③ 换行只允许在：连词前、介词前、主语短语结束后——绝不在词中间截断。\n"
                "④ 换行后两行字符量尽量均衡，避免悬殊一长一短。"
            ),
            # layout_hint=(
            #     "标题贴回海报时为横向标题区。"
            #     "先评估该语言文案的视觉宽度：日语、泰语等字符紧凑的语种，或任何视觉上明显短小的文案，"
            #     "必须使用单行渲染，不要换行。"
            #     "对于字符较多、视觉上明显偏长的语种（如俄语、罗马尼亚语、波兰语等），"
            #     "若单行确实显得拥挤，只允许在语法自然边界处换一次行："
            #     "主语短语结束后、介词或连词之前——绝不在词中间或不完整的语法单元处截断，最多两行。"
            # ),
            languages=[
                Language(lang="日语",     text="愛が終わりを告げたとき"),
                Language(lang="西语",     text="Cuando el amor se alejó"),
                Language(lang="葡语",     text="Quando o amor foi embora"),
                Language(lang="印尼",     text="Saat Cinta Berjalan Pergi"),
                Language(lang="泰语",     text="เมื่อรักจากไป"),
                Language(lang="德语",     text="Als die Liebe fortging"),
                Language(lang="法语",     text="Quand l'Amour s'en va"),
                Language(lang="韩语",     text="사랑이 떠나갔을 때"),
                Language(lang="波兰",     text="Gdy miłość odeszła"),
                Language(lang="意大利",   text="Quando l'amore ti volta le spalle"),
                Language(lang="俄语",     text="Когда любовь ушла"),
                Language(lang="罗马尼亚", text="Când iubirea a dispărut"),
                Language(lang="阿拉伯语", text="حين مضى الحب"),
                Language(lang="捷克",     text="Když láska odešla"),
                Language(lang="保加利亚", text="Когато любовта си отиде"),
            ],
        ),
    ],

    # ── 2. 渲染参数（必填）───────────────────────────────────────────────────
    size="auto",        # "1024x1024" | "1536x1024" | "1024x1536" | "auto"
    quality="high",          # "low" | "medium" | "high" | "auto"
    output_format="png",     # "png" | "webp" | "jpeg"

    # background 与 chroma_key_color 联动，三种合法组合（不得混用）：
    #   ① chroma_key_color="#00FF00" + background="auto"          推荐：绿底，后期 chroma_key 抠图
    #   ② chroma_key_color=None      + background="auto"          prompt 引导透明，效果有限
    #   ③ chroma_key_color=None      + background="transparent"   API 级透明，需 Tier 3+（gpt-image-2）
    # ❌ 禁止：chroma_key_color 有值 + background="transparent"（prompt 要绿底与 API 要透明冲突）
    background="auto",  # chroma_key_color=None 时必须用 transparent（组合③）；否则改回 "auto" 并设 chroma_key_color="#00FF00"

    # ── 3. 运行参数（可选，不填走默认值）─────────────────────────────────────
    chroma_key_color="#00FF00",  # None + background="transparent" = API 级透明（推荐，需 Tier 3+）
    extra_prompt=(
        "高清、仅标题文字、大号主标题比例（文字充满画幅宽度的85–95%）。\n"
        "字形必须沉重粗犷：主笔极厚，是重量级电影海报标题字，绝非纤细衬线体。\n"
        "严格还原参考图文字本体的设计语言："
        "破碎石质纹理、凿刻裂纹、磨损颗粒、砂砾斑点，字母表面充满厚重的做旧痕迹；"
        "字母周围允许有少量石屑碎片飞溅，增强戏剧感。\n"
        "⚠️ 参考图文字周围存在大片灰雾/烟雾光晕——这是原图的拍摄/制作缺陷，严禁复现。\n"
        "非拉丁字母语种（日语、韩语、泰语、阿拉伯语、西里尔字母等）："
        "保持本语种字形结构，但字重、纹理、残损感必须与参考图英文标题同等厚重，"
        "禁止使用毛笔/书法/手写风格，应呈现石刻/金属凿刻的沉重质感。\n"
        "严禁：文字背板、刷痕底、墨迹底、色块底、横条底、徽章、banner、title lockup 底托。\n"
        "严禁：投影、外发光、边缘阴影、拖尾阴影、地面阴影、环境阴影、颜色光晕、轮廓外扩色带、"
        "任何形式的字母边缘羽化或模糊扩散。\n"
        "字母边缘硬朗干净，可有正常的破损毛边纹理，但不得有任何形式的软化或扩散效果。"
    ),
    workers=8,
    # input_image_detail="high",
    # input_fidelity=None,   # gpt-image-2 不支持，设此参数会 400；gpt-image-1/1.5 可设 "low"/"high"

    # ── 4. API 凭证（可选，不填走环境变量 / 默认值）──────────────────────────
    # api_key="",
    response_model="gpt-5.4",
    image_model="gpt-image-2",   # 切换模型时参数兼容性见 Config.image_model 注释
)


# ── 常量 ──────────────────────────────────────────────────────────────────────

STYLE_PROBE_PROMPT = """\
Analyze this title image and describe the visual design style of the LETTERFORMS ONLY.
Ignore any background, board, plaque, panel, canvas, atmospheric glow, haze, fog, or shadow behind or around the text — describe only what belongs to the letters themselves.

Output a single dense English paragraph suitable for use in an image generation prompt. Be precise and generative.

Cover only the following aspects of the letterforms themselves:
- Stroke weight and overall letter mass: is the typeface HEAVY/BOLD or light/thin? Describe the visual weight of the main strokes — thick slab, medium, or hairline-dominant.
- Letter dimensionality: flat / subtly embossed / 3D beveled / carved / extruded
- Material and surface texture: what the letter surfaces look like (metal, stone, glass, painted, printed); texture details inside the strokes
- Lighting on the letterforms: highlight direction and placement, color temperature, how light interacts with the letter surfaces and edges
- Color palette of the letters: fill color, stroke or outline color, any gradients within the letterforms — describe the letter color only, not any background color
- Special effects ON or immediately around the letters: cracks, distress, wear, abrasion, debris particles or fragments adjacent to the letters — note their presence and style
- Typography character: serif style, stroke weight contrast, condensed or expanded proportions, decorative details, overall weight and mood
- Composition scale: how large the text fills the frame — e.g. "letters fill nearly the full frame width" or "compact centered cluster"
- Overall cinematic / genre mood

Do NOT mention or describe: background color, background texture, atmospheric glow or haze behind the text, the plaque or board silhouette, shadows cast behind the text, or any element that is not part of the letterforms themselves.

Output ONLY the style description paragraph — no headers, no preamble, no explanation.\
"""

PROMPT_TEMPLATE = """\
Generate a high-resolution standalone title graphic. {bg_header}

== STYLE (letterforms only — ignore any background, glow, haze, or shadow behind text) ==
{locked_style_desc}

== TEXT ==
Exact text to render: {target_text}
Language: {language}
Reproduce every character exactly — do not add, omit, alter, or paraphrase any character.
For non-Latin scripts (Japanese, Korean, Thai, Arabic, Cyrillic, etc.): preserve native glyph structure but apply the same stroke weight, surface texture, distress level, and cinematic drama as the style description above.

== LAYOUT ==
Placement context: {layout_hint}
Line breaks: {linebreak_instruction}
Maximum lines: {max_lines}
Scale: Render the title LARGE — main-title proportions. The text block must fill 85–95%% of the frame width. Do not render small, compact, or center-pinned text.

== TECHNICAL REQUIREMENTS ==
{bg_requirement}
- Letterform weight: HEAVY and BOLD — thick main strokes with substantial visual mass, matching the reference weight
- No drop shadow, outer glow, halo, blur, or soft edge of any kind — letter edges must be hard and crisp
- No backing plate, brush stroke, banner, badge, ink splash, or any non-text carrier element
- Centered composition, complete and uncropped
- Output ready as an isolated title layer for poster compositing
{extra_prompt}\
"""


# ── 工具函数 ──────────────────────────────────────────────────────────────────

def _safe_name(name: str) -> str:
    return re.sub(r'[/\\:*?"<>|]', "-", name) or "unnamed"


def _model_safe(model: str) -> str:
    return re.sub(r'[/\\:*?"<>|]', "-", model) or "unnamed"


def _image_to_data_url(src: str) -> str:
    """Load image from local path or HTTPS URL, return data URL string."""
    if src.startswith("http://") or src.startswith("https://"):
        with urllib.request.urlopen(src) as resp:  # nosec — URL 来自用户配置
            data = resp.read()
        fname = src.split("/")[-1].split("?")[0] or "image.png"
        mime = mimetypes.guess_type(fname)[0] or "image/png"
    else:
        p = Path(src)
        data = p.read_bytes()
        mime = mimetypes.guess_type(p.name)[0] or "image/png"
    return f"data:{mime};base64,{base64.b64encode(data).decode()}"


def _bg_parts(chroma_key_color: str | None) -> tuple[str, str]:
    """Return (bg_header, bg_requirement) based on background strategy."""
    if chroma_key_color:
        hex_c = chroma_key_color.lstrip("#").upper()
        r, g, b = int(hex_c[0:2], 16), int(hex_c[2:4], 16), int(hex_c[4:6], 16)
        header = (
            f"Output as PNG with a perfectly solid flat background color "
            f"#{hex_c} / RGB({r},{g},{b}). No transparency."
        )
        requirement = (
            f"- Background: solid flat uniform #{hex_c} / RGB({r},{g},{b}). "
            "Completely uniform — absolutely no gradients, no vignette, no noise, no texture. "
            "The background must be a single pure color."
        )
    else:
        header = "Output as a transparent PNG."
        requirement = (
            "- Transparent background: all pixels outside the text body and any essential stroke "
            "must be fully transparent (alpha = 0)."
        )
    return header, requirement


def _auto_linebreak(text: str, lang: str) -> str:
    """Pass through user-specified \\n; for plain text, only mark long CJK as needing a split."""
    if "\n" in text:
        return text
    cjk_langs = {"日语", "韩语", "繁体", "中文"}
    if lang in cjk_langs:
        if len(text.replace(" ", "")) <= 9:
            return text
        mid = len(text) // 2
        return text[:mid] + "\n" + text[mid:]
    return text


def _build_prompt(text: str, lang: str, layout_hint: str, style_desc: str, cfg: Config) -> str:
    processed = _auto_linebreak(text, lang)
    if "\n" in processed:
        linebreak_instruction = (
            "The text above already contains explicit line breaks — follow them exactly."
        )
    else:
        linebreak_instruction = (
            "Assess the visual width of the rendered text for this specific language and script. "
            "If it fits comfortably on one line, use a SINGLE line — do not wrap. "
            "If it is too long, break at ONE natural grammatical boundary only: "
            "after the subject phrase, before a preposition, or at a conjunction — "
            "never mid-word, never mid-grammatical-unit."
        )
    bg_header, bg_requirement = _bg_parts(cfg.chroma_key_color)
    return PROMPT_TEMPLATE.format(
        bg_header=bg_header,
        bg_requirement=bg_requirement,
        locked_style_desc=style_desc or "(no style reference — use cinematic poster typography)",
        target_text=processed,
        language=lang,
        layout_hint=layout_hint,
        linebreak_instruction=linebreak_instruction,
        extra_prompt=cfg.extra_prompt,
        max_lines=cfg.max_lines,
    )


# ── 风格探针 ──────────────────────────────────────────────────────────────────

def probe_style(client: OpenAI, ref_images: list[str], cfg: Config) -> str:
    content: list[dict] = []
    for src in ref_images:
        content.append({
            "type": "input_image",
            "image_url": _image_to_data_url(src),
            "detail": cfg.input_image_detail,
        })
    content.append({"type": "input_text", "text": STYLE_PROBE_PROMPT})
    response = client.responses.create(
        model=cfg.response_model,
        input=[{"role": "user", "content": content}],
        timeout=cfg.request_timeout_sec,
    )
    for item in response.output:
        if getattr(item, "type", None) == "message":
            for c in getattr(item, "content", []):
                if getattr(c, "type", None) == "output_text":
                    return c.text.strip()
    raise RuntimeError(f"probe_style 未返回文本，response={response}")


# ── 核心 API 调用 ──────────────────────────────────────────────────────────────

def call_one(client: OpenAI, job: Job, cfg: Config) -> list[Path]:
    task_log = logging.getLogger(job.task_name)
    dim = job.key.split("|")[-1]
    ms = _model_safe(cfg.image_model)
    out_path = job.task_output_dir / f"{dim}_01_{ms}.{cfg.output_format}"

    content: list[dict] = [{"type": "input_text", "text": job.prompt}]
    for src in job.ref_images:
        content.append({
            "type": "input_image",
            "image_url": _image_to_data_url(src),
            "detail": cfg.input_image_detail,
        })

    tool: dict = {
        "type": "image_generation",
        "model": cfg.image_model,
        "action": "edit" if job.ref_images else "generate",
        "size": cfg.size,
        "quality": cfg.quality,
        "background": cfg.background,
        "output_format": cfg.output_format,
    }
    if cfg.input_fidelity:
        tool["input_fidelity"] = cfg.input_fidelity
    if cfg.moderation:
        tool["moderation"] = cfg.moderation

    task_log.info("→ [%s] %s  draw %d", job.task_name, job.lang, job.draw_idx)

    response = client.responses.create(
        model=cfg.response_model,
        input=[{"role": "user", "content": content}],
        tools=[tool],
        tool_choice={"type": "image_generation"},
        timeout=cfg.request_timeout_sec,
    )

    image_calls = [
        o for o in response.output
        if getattr(o, "type", None) == "image_generation_call"
    ]
    if not image_calls:
        raise RuntimeError(f"未收到 image_generation_call，output={response.output}")

    img_call = image_calls[0]
    if getattr(img_call, "revised_prompt", None):
        task_log.info("← revised_prompt [%s/%s]:\n%s", job.task_name, job.lang, img_call.revised_prompt)
    if not getattr(img_call, "result", None):
        raise RuntimeError("image_generation_call.result 为空")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(base64.b64decode(img_call.result))
    return [out_path]


# ── 重试 ──────────────────────────────────────────────────────────────────────

_RETRYABLE_STATUS: frozenset[int] = frozenset({408, 409, 429, 500, 502, 503, 504})


def retry_call(client: OpenAI, job: Job, cfg: Config) -> list[Path]:
    last_exc: Exception | None = None
    for attempt in range(cfg.server_error_retries + 1):
        try:
            return call_one(client, job, cfg)
        except APIStatusError as exc:
            if exc.status_code not in _RETRYABLE_STATUS:
                raise
            last_exc = exc
        except APIConnectionError as exc:
            last_exc = exc
        if attempt < cfg.server_error_retries:
            wait = cfg.retry_backoff_sec * (cfg.retry_backoff_factor ** attempt)
            logging.getLogger(job.task_name).warning(
                "重试 %d/%d，%.1fs 后，原因：%s", attempt + 1, cfg.server_error_retries, wait, last_exc
            )
            time.sleep(wait)
    raise last_exc  # type: ignore[misc]


# ── Job 构建 ──────────────────────────────────────────────────────────────────

def build_job_list(cfg: Config, run_dir: Path, create_dirs: bool = True) -> list[Job]:
    jobs: list[Job] = []
    for task in cfg.tasks:
        task_dir = run_dir / _safe_name(task.task_name)
        if create_dirs:
            task_dir.mkdir(parents=True, exist_ok=True)
        layout_hint = task.layout_hint or cfg.default_layout_hint
        for lang_entry in task.languages:
            prompt = _build_prompt(
                lang_entry.text, lang_entry.lang, layout_hint, task.style_desc, cfg
            )
            for didx in range(1, task.draws_per_prompt + 1):
                jobs.append(Job(
                    key=f"{task.task_name}|{lang_entry.lang}_d{didx:02d}",
                    task_name=task.task_name,
                    lang=lang_entry.lang,
                    text=lang_entry.text,
                    draw_idx=didx,
                    prompt=prompt,
                    ref_images=task.ref_images,
                    task_output_dir=task_dir,
                ))
    return jobs


# ── 报告写出 ──────────────────────────────────────────────────────────────────

def write_task_report(results: list[Result], task_name: str, task_dir: Path, write_md: bool = True) -> Path | None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    succeeded = sum(1 for r in results if r.saved_paths)
    task_log = logging.getLogger(task_name)

    task_log.info("── 任务完成摘要 %s ──", task_name)
    task_log.info("完成时间：%s  统计：%d 个 job，成功 %d，失败 %d",
                  now, len(results), succeeded, len(results) - succeeded)
    for r in sorted(results, key=lambda x: x.job.key):
        dim = r.job.key.split("|")[-1]
        if r.saved_paths:
            task_log.info("[%s]  ✓  %s", dim, r.saved_paths[0].name)
        else:
            task_log.error("[%s]  ✗  原因：%s", dim, r.error)

    log.info("✓ 任务完成  %s  成功 %d / 失败 %d", task_name, succeeded, len(results) - succeeded)

    if not write_md:
        return None

    task_dir.mkdir(parents=True, exist_ok=True)

    md_lines = [f"# 任务报告：{task_name}\n\n生成时间：{now}\n"]
    by_lang: dict[str, list[Result]] = defaultdict(list)
    for r in results:
        by_lang[r.job.lang].append(r)
    seen_langs: list[str] = []
    for r in results:
        if r.job.lang not in seen_langs:
            seen_langs.append(r.job.lang)
    for lang in seen_langs:
        group = sorted(by_lang[lang], key=lambda x: x.job.draw_idx)
        md_lines.append(f"\n## {lang}：{group[0].job.text}\n\n")
        for r in group:
            if r.saved_paths:
                for p in r.saved_paths:
                    md_lines.append(f"![{p.name}]({p.name})\n")
            else:
                md_lines.append(f"_生成失败：{r.error}_\n")

    report_path = task_dir / "report.md"
    report_path.write_text("".join(md_lines), encoding="utf-8")
    return report_path


def write_report(results: list[Result], run_dir: Path) -> Path:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    succeeded = sum(1 for r in results if r.saved_paths)
    failed = len(results) - succeeded
    lines = [
        "# 全局报告\n\n",
        f"生成时间：{now}\n\n",
        f"总计：{len(results)} 个 job，成功 {succeeded}，失败 {failed}\n",
    ]
    by_task: dict[str, list[Result]] = defaultdict(list)
    for r in results:
        by_task[r.job.task_name].append(r)
    for task_name, task_results in by_task.items():
        ok = sum(1 for r in task_results if r.saved_paths)
        lines.append(f"\n## {task_name}（成功 {ok} / 失败 {len(task_results) - ok}）\n\n")
        for r in sorted(task_results, key=lambda x: x.job.key):
            if r.saved_paths:
                rel = r.saved_paths[0].relative_to(run_dir)
                lines.append(f"![{r.job.key}]({rel})\n")
            else:
                lines.append(f"- `{r.job.key}` _失败：{r.error}_\n")

    report_path = run_dir / "summary_report.md"
    report_path.write_text("".join(lines), encoding="utf-8")
    log.info("✓ 汇总报告已写出  %s", report_path)
    return report_path


# ── 并发执行 ──────────────────────────────────────────────────────────────────

def run_jobs(client: OpenAI, jobs: list[Job], cfg: Config) -> list[Result]:
    results: list[Result] = []
    lock = threading.Lock()
    task_total: dict[str, int] = defaultdict(int)
    task_done: dict[str, int] = defaultdict(int)
    task_results: dict[str, list[Result]] = defaultdict(list)

    for job in jobs:
        task_total[job.task_name] += 1

    def execute(job: Job) -> Result:
        task_log = logging.getLogger(job.task_name)
        try:
            paths = retry_call(client, job, cfg)
            r = Result(job=job, saved_paths=paths)
            task_log.info("✓ 完成  [%s]  → %s", job.key, paths[0].name)
        except Exception as exc:
            r = Result(job=job, saved_paths=[], error=exc)
            task_log.error("✗ 失败  [%s]  原因：%s", job.key, exc)
        return r

    with ThreadPoolExecutor(max_workers=cfg.workers) as executor:
        futures = {executor.submit(execute, job): job for job in jobs}
        for future in as_completed(futures):
            result = future.result()
            task_name = result.job.task_name
            needs_task_report = False
            with lock:
                results.append(result)
                task_results[task_name].append(result)
                task_done[task_name] += 1
                if task_done[task_name] == task_total[task_name]:
                    needs_task_report = True
            if needs_task_report:
                write_task_report(task_results[task_name], task_name, result.job.task_output_dir, write_md=cfg.write_report)

    return results


# ── Dry-run ───────────────────────────────────────────────────────────────────

def _dry_run(cfg: Config) -> None:
    if not cfg.tasks:
        log.warning("cfg.tasks 为空，无任务可执行")
        return

    for task in cfg.tasks:
        if not task.style_desc:
            task.style_desc = "(将在运行时自动 probe_style)"

    jobs = build_job_list(cfg, Path(cfg.output_dir) / Path(__file__).stem / "dry_run", create_dirs=False)
    rounds = math.ceil(len(jobs) / cfg.workers)
    sep = "─" * 60

    print(f"\n{sep}")
    print("  配置摘要")
    print(sep)
    print(f"  response_model：{cfg.response_model}  image_model：{cfg.image_model}")
    print(f"  quality：{cfg.quality}  size：{cfg.size}")
    print(f"  background：{cfg.background}  output_format：{cfg.output_format}")
    print(f"  chroma_key_color：{cfg.chroma_key_color}  max_lines：{cfg.max_lines}")
    effective_dir = Path(cfg.output_dir) / Path(__file__).stem / "<YYYYMMDD_HHMMSS>"
    print(f"  workers：{cfg.workers}  超时：{cfg.request_timeout_sec}s  重试：{cfg.server_error_retries}")
    print(f"  输出目录：{effective_dir}")
    print(f"\n{sep}")
    print(f"  Job 清单（共 {len(jobs)} 个，预计 {rounds} 并发轮）")
    print(sep)
    for job in jobs:
        action = "edit" if job.ref_images else "generate"
        print(f"  [{job.key}]  action={action}  text={job.text!r}")
    print()


# ── main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    if "--help" in sys.argv:
        print(__doc__)
        return

    if "--dry-run" in sys.argv:
        _dry_run(cfg)
        return

    api_key = cfg.api_key or os.environ.get("OPENAI_API_KEY", "")
    if not api_key:
        log.error("未配置 API Key：请在 cfg.api_key 填写或设置 OPENAI_API_KEY 环境变量")
        sys.exit(1)

    if not cfg.tasks:
        log.error("cfg.tasks 为空，请至少配置一个任务")
        sys.exit(1)

    for task in cfg.tasks:
        for ref in task.ref_images:
            if not Path(ref).exists():
                log.error("参考图不存在：%s", ref)
                sys.exit(1)

    needs_output = cfg.log_to_file or cfg.write_report
    client = OpenAI(api_key=api_key, timeout=cfg.request_timeout_sec, max_retries=0)
    run_dir = Path(cfg.output_dir) / Path(__file__).stem / datetime.now().strftime("%Y%m%d_%H%M%S")
    if needs_output:
        run_dir.mkdir(parents=True, exist_ok=True)

    _log_fmt = logging.Formatter("%(asctime)s  %(levelname)-8s  %(message)s", datefmt="%H:%M:%S")
    if cfg.log_to_file:
        _log_path = run_dir / "summary_run.log"
        _fh = logging.FileHandler(_log_path, encoding="utf-8")
        _fh.setFormatter(_log_fmt)
        root = logging.getLogger()
        if not any(getattr(h, "baseFilename", None) == str(_log_path.resolve()) for h in root.handlers):
            root.addHandler(_fh)

    # 任务目录 + 实时日志：在并发 job 之前完成，确保 FileHandler 就绪
    if cfg.log_to_file:
        for task in cfg.tasks:
            task_dir = run_dir / _safe_name(task.task_name)
            task_dir.mkdir(parents=True, exist_ok=True)
            _task_fh = logging.FileHandler(task_dir / "run.log", encoding="utf-8")
            _task_fh.setFormatter(_log_fmt)
            logging.getLogger(task.task_name).addHandler(_task_fh)

    # 风格探针：各任务顺序执行（在并发 job 之前完成）
    for task in cfg.tasks:
        task_log = logging.getLogger(task.task_name)
        if task.style_desc:
            task_log.info("[%s] 使用手动风格描述", task.task_name)
            continue
        if not task.ref_images:
            task_log.warning("[%s] 无参考图，style_desc 留空", task.task_name)
            continue
        task_log.info("[%s] 提取风格描述（ref_images=%s）...", task.task_name, task.ref_images)
        try:
            task.style_desc = probe_style(client, task.ref_images, cfg)
            preview = task.style_desc[:200] + ("..." if len(task.style_desc) > 200 else "")
            task_log.info("[%s] 风格描述（摘要）：%s", task.task_name, preview)
            task_log.info("[%s] 风格描述（完整）：\n%s", task.task_name, task.style_desc)
        except Exception as exc:
            task_log.warning("[%s] 风格描述提取失败（%s），使用空描述继续", task.task_name, exc)
            task.style_desc = ""

    jobs = build_job_list(cfg, run_dir, create_dirs=needs_output)
    rounds = math.ceil(len(jobs) / cfg.workers)
    log.info(
        "response_model：%s  image_model：%s  quality：%s  size：%s  workers：%d  总 job：%d  预计 %d 轮%s",
        cfg.response_model, cfg.image_model, cfg.quality, cfg.size, cfg.workers, len(jobs), rounds,
        f"  输出：{run_dir}" if needs_output else "",
    )

    results = run_jobs(client, jobs, cfg)
    if cfg.write_report:
        write_report(results, run_dir)

    succeeded = sum(1 for r in results if r.saved_paths)
    failed = len(results) - succeeded
    log.info("全部完成  成功 %d  失败 %d 个 job", succeeded, failed)

    if failed == len(results):
        sys.exit(1)


if __name__ == "__main__":
    main()
