"""
Images API 批量图片生成工具

功能：
    - 支持 Text-to-Image（纯文生图）和 Image Edit（参考图编辑 / Inpainting）
    - 多提示词：每个 Task 可含多条提示词，各自独立抽卡
    - 多次抽卡：每条提示词可生成 N 张（draws_per_prompt），并发执行
    - 多线程：ThreadPoolExecutor，workers 可配置
    - 自动重试：可重试状态码指数退避，不可重试错误直接终止该 job
    - 结构化输出：output/<timestamp>/<task_name>/，含任务级和全局 report.md

依赖：
    Python 依赖：
        openai>=1.30.0（见 pyproject.toml）
        python-dotenv>=1.0.0（见 pyproject.toml）

配置方式：
    编辑脚本顶部 cfg = Config(...)，无需命令行参数。
    参考注释中的推荐配置预设和可选项说明。

输出：
    data/poc_images_api/<YYYYMMDD_HHMMSS>/
    ├── summary_run.log     ← log_to_file=True 时生成
    ├── summary_report.md   ← write_report=True 时生成
    └── <task_name>/
        ├── run.log         ← 任务日志：该任务所有 job 结果
        ├── report.md       ← 任务报告
        └── p{pidx:02d}_d{didx:02d}_01_{model}.{ext}

运行方式：
    uv run scripts/poc_images_api.py
    uv run scripts/poc_images_api.py --help
    uv run scripts/poc_images_api.py --dry-run
"""

import base64
import io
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
    # 可选："1024x1024"（正方形）| "1536x1024"（横版 3:2）| "1024x1536"（竖版 2:3）| "auto"
    # 自定义：两边为 16 的倍数，最长边 ≤3840，宽高比 ≤3:1，总像素 655360–8294400

    quality: str
    # 可选："low"（~272 token，草图）| "medium"（~1056 token，推荐）| "high"（~4160 token，交付）| "auto"

    background: str
    # 可选："auto" | "opaque" | "transparent"（transparent 须配合 output_format=png 或 webp）

    output_format: str
    # 可选："png"（支持透明）| "webp"（支持透明，更小）| "jpeg"（不支持透明）

    # ── 3. 运行参数（有合理默认值，通常不改）─────────────────────────────────
    workers: int = 4                    # 并发线程数，建议 2–8，不超过 10
    request_timeout_sec: float = 300.0  # 单次请求超时（秒），复杂 prompt 生图可达 3–5 分钟，建议 ≥180
    server_error_retries: int = 0       # 可重试失败后的重试次数；0=失败直接报错，不重试
    retry_backoff_sec: float = 2.0      # 首次重试前等待秒数
    retry_backoff_factor: float = 2.0   # 退避倍数；第 n 次 = backoff_sec × factor^(n-1)
    log_to_file: bool = True   # False：只输出终端日志，不写 summary_run.log / run.log
    write_report: bool = True  # False：跳过写出 summary_report.md / report.md

    # ── 4. API 凭证（配置一次，通常不改）─────────────────────────────────────
    api_key: str = ""                   # 直接填写；留空则走 OPENAI_API_KEY 环境变量
    model: str = "gpt-image-2"

    def __post_init__(self) -> None:
        assert 1 <= self.workers <= 10, "workers 必须在 1–10 之间"
        assert self.request_timeout_sec > 0, "request_timeout_sec 必须大于 0"
        assert self.server_error_retries >= 0
        if self.background == "transparent":
            assert self.output_format in ("png", "webp"), (
                "background=transparent 须配合 output_format=png 或 webp"
            )


# ── Task ──────────────────────────────────────────────────────────────────────

@dataclass
class Task:
    task_name: str                                             # 任务名，用于目录名，禁止含路径分隔符
    draws_per_prompt: int                                      # 每条提示词的抽卡次数，必须在 cfg 中显式填写
    prompts: list[str] = field(default_factory=list)           # 提示词列表，每条独立抽卡
    reference_images: list[str] = field(default_factory=list)  # 参考图路径或 URL；有则走 images.edit
    mask: str | None = None                                    # Inpainting 蒙版路径，须含 alpha 通道


# ── Job / Result ──────────────────────────────────────────────────────────────

@dataclass
class Job:
    key: str                    # "{task_name}|p{pidx:02d}_d{didx:02d}"，唯一标识
    task_name: str
    prompt: str
    prompt_idx: int             # 提示词序号，用于报告分组
    draw_idx: int               # 抽卡序号（从 1 开始）
    reference_images: list[str]
    mask: str | None
    task_output_dir: Path


@dataclass
class Result:
    job: Job
    saved_paths: list[Path]     # 空列表表示此 job 失败
    elapsed_sec: float = 0.0
    error: Exception | None = None


# ── 推荐配置预设（取消注释替换下方 cfg = Config(...)）────────────────────────────
#
# 【草图 / 快速预览】token 消耗最低，适合方案验证
# cfg = Config(
#     quality="low", size="1024x1024", workers=8,
#     tasks=[...]
# )
#
# 【标准输出】质量与速度平衡（当前默认）
# cfg = Config(
#     quality="medium", size="1024x1024", workers=4,
#     tasks=[...]
# )
#
# 【高质量交付】最终稿，token 消耗约为 medium 的 4 倍，建议 workers=2
# cfg = Config(
#     quality="high", size="1024x1536", workers=2,
#     tasks=[...]
# )
#
# 【透明背景】适合需要后期合成的产品图
# cfg = Config(
#     quality="medium", background="transparent", output_format="png", workers=4,
#     tasks=[...]
# )

cfg = Config(
    # ── 1. 任务（每次运行必改）────────────────────────────────────────────────
    tasks=[
        Task(
            task_name="示例_文生图",
            draws_per_prompt=1,
            prompts=[
                """
                请根据【transformer模型架构】生成一张高质量竖版「科普百科图」。
这张图不是普通海报，也不是单纯插画，而是一张兼具"图鉴感、百科感、信息结构感、收藏感"的模块化科普信息图。整体风格参考高级博物图鉴、现代百科书页、生活方式知识卡和社交媒体高传播信息图的结合。

请让画面包含：
- 一个清晰漂亮的主题主视觉
- 若干局部特征放大细节
- 多个圆角模块化信息分区
- 清楚的标题层级与重点标签
- 简洁但丰富的百科内容
- 可视化评分、要点总结或Top 5模块

内容栏目请根据主题自动适配，优先从这些方向中选择并合理组合：
基础档案、分类信息、外观特征、习性/生态、形成机制/结构组成、生长或使用条件、养护或维护建议、风险与注意事项、适合人群或适用场景、优缺点对比、快速评分卡。

视觉要求：
浅色干净背景，柔和配色，轻阴影，精致小图标，圆角信息框，整洁排版，信息密度高但不拥挤，阅读体验好。整体必须像真正可以发布、阅读、收藏、系列化生产的科普百科卡，而不是广告图。

请不要做成普通商业宣传海报。要突出"知识整理 + 模块信息 + 图鉴式展示"的特征。
                """,
                            """
                请根据【timesnet模型架构】生成一张高质量竖版「科普百科图」。
这张图不是普通海报，也不是单纯插画，而是一张兼具"图鉴感、百科感、信息结构感、收藏感"的模块化科普信息图。整体风格参考高级博物图鉴、现代百科书页、生活方式知识卡和社交媒体高传播信息图的结合。

请让画面包含：
- 一个清晰漂亮的主题主视觉
- 若干局部特征放大细节
- 多个圆角模块化信息分区
- 清楚的标题层级与重点标签
- 简洁但丰富的百科内容
- 可视化评分、要点总结或Top 5模块

内容栏目请根据主题自动适配，优先从这些方向中选择并合理组合：
基础档案、分类信息、外观特征、习性/生态、形成机制/结构组成、生长或使用条件、养护或维护建议、风险与注意事项、适合人群或适用场景、优缺点对比、快速评分卡。

视觉要求：
浅色干净背景，柔和配色，轻阴影，精致小图标，圆角信息框，整洁排版，信息密度高但不拥挤，阅读体验好。整体必须像真正可以发布、阅读、收藏、系列化生产的科普百科卡，而不是广告图。

请不要做成普通商业宣传海报。要突出"知识整理 + 模块信息 + 图鉴式展示"的特征。
                """,
            ],
        ),
        # Task(
        #     task_name="示例_参考图编辑",
        #     draws_per_prompt=2,
        #     prompts=["Keep the layout, replace the title with glowing neon style"],
        #     reference_images=["./reference.png"],   # 本地路径或 HTTPS URL，最多 16 张
        #     mask=None,                              # Inpainting 蒙版，不需要则留 None
        # ),
    ],

    # ── 2. 渲染参数（必填）───────────────────────────────────────────────────
    size="1024x1024",        # "1024x1024" | "1536x1024" | "1024x1536" | "auto"
    quality="high",        # "low" | "medium" | "high" | "auto"
    background="auto",             # "auto" | "opaque"（transparent 需 Tier 3+ 账户）
    output_format="png",     # "png" | "webp" | "jpeg"

    # ── 3. 运行参数（可选，不填走默认值）─────────────────────────────────────
    # workers=4,             # 并发线程数，建议 2–8
    # request_timeout_sec=300.0,
    server_error_retries=0,

    # ── 4. API 凭证（可选，不填走 OPENAI_API_KEY 环境变量）───────────────────
    # api_key="",
    model="gpt-image-2",
)


# ── 工具函数 ──────────────────────────────────────────────────────────────────

def _safe_name(name: str) -> str:
    return re.sub(r'[/\\:*?"<>|]', "-", name) or "unnamed"


def _model_safe(model: str) -> str:
    return re.sub(r'[/\\:*?"<>|]', "-", model) or "unnamed"


def _load_image(src: str) -> tuple[str, io.BytesIO, str]:
    """Load image from local path or HTTPS URL, return (filename, buffer, mime)."""
    if src.startswith("http://") or src.startswith("https://"):
        with urllib.request.urlopen(src) as resp:  # nosec — URL 来自用户配置
            data = resp.read()
        fname = src.split("/")[-1].split("?")[0] or "image.png"
        mime = mimetypes.guess_type(fname)[0] or "image/png"
    else:
        p = Path(src)
        data = p.read_bytes()
        fname = p.name
        mime = mimetypes.guess_type(fname)[0] or "image/png"
    return (fname, io.BytesIO(data), mime)


# ── 核心 API 调用 ──────────────────────────────────────────────────────────────

def call_one(client: OpenAI, job: Job, cfg: Config) -> list[Path]:
    dim = job.key.split("|")[-1]
    ms = _model_safe(cfg.model)
    out_path = job.task_output_dir / f"{dim}_01_{ms}.{cfg.output_format}"

    common: dict = dict(
        model=cfg.model,
        prompt=job.prompt,
        size=cfg.size,
        quality=cfg.quality,
        background=cfg.background,
        output_format=cfg.output_format,
        n=1,
    )

    logging.getLogger(job.task_name).info("→ 发送 prompt [%s]:\n%s", job.key, job.prompt.strip())

    if job.reference_images:
        images = [_load_image(src) for src in job.reference_images]
        image_arg = images[0] if len(images) == 1 else images
        kwargs: dict = {**common, "image": image_arg}
        if job.mask:
            kwargs["mask"] = _load_image(job.mask)
        resp = client.images.edit(**kwargs)
    else:
        resp = client.images.generate(**common)

    if getattr(resp.data[0], "revised_prompt", None):
        log.info("← revised_prompt [%s]:\n%s", job.key, resp.data[0].revised_prompt)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(base64.b64decode(resp.data[0].b64_json))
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
            logging.getLogger(job.task_name).warning("重试 %d/%d，%.1fs 后，原因：%s", attempt + 1, cfg.server_error_retries, wait, last_exc)
            time.sleep(wait)
    raise last_exc  # type: ignore[misc]


# ── Job 构建 ──────────────────────────────────────────────────────────────────

def build_job_list(cfg: Config, run_dir: Path, create_dirs: bool = True) -> list[Job]:
    jobs: list[Job] = []
    for task in cfg.tasks:
        task_dir = run_dir / _safe_name(task.task_name)
        if create_dirs:
            task_dir.mkdir(parents=True, exist_ok=True)
        for pidx, prompt in enumerate(task.prompts):
            for didx in range(1, task.draws_per_prompt + 1):
                jobs.append(Job(
                    key=f"{task.task_name}|p{pidx:02d}_d{didx:02d}",
                    task_name=task.task_name,
                    prompt=prompt,
                    prompt_idx=pidx,
                    draw_idx=didx,
                    reference_images=task.reference_images,
                    mask=task.mask,
                    task_output_dir=task_dir,
                ))
    return jobs


# ── 报告写出 ──────────────────────────────────────────────────────────────────

def write_task_report(results: list[Result], task_name: str, task_dir: Path, task_elapsed_sec: float = 0.0, write_md: bool = True) -> Path | None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    task_log = logging.getLogger(task_name)
    succeeded = sum(1 for r in results if r.saved_paths)

    task_log.info("── 任务完成摘要 %s ──", task_name)
    task_log.info("完成时间：%s  统计：%d 个 job，成功 %d，失败 %d",
                  now, len(results), succeeded, len(results) - succeeded)
    for r in sorted(results, key=lambda x: x.job.key):
        dim = r.job.key.split("|")[-1]
        if r.saved_paths:
            task_log.info("[%s]  ✓  %s", dim, r.saved_paths[0].name)
        else:
            task_log.error("[%s]  ✗  原因：%s", dim, r.error)
    job_times = [r.elapsed_sec for r in results if r.saved_paths]
    if job_times:
        avg_t = sum(job_times) / len(job_times)
        task_log.info(
            "耗时统计  墙钟 %.1fs  成功 %d 个 job  avg %.1fs  min %.1fs  max %.1fs",
            task_elapsed_sec, len(job_times), avg_t, min(job_times), max(job_times),
        )
    else:
        task_log.info("耗时统计  墙钟 %.1fs  无成功 job", task_elapsed_sec)

    log.info("✓ 任务完成  %s  成功 %d / 失败 %d  墙钟 %.1fs", task_name, succeeded, len(results) - succeeded, task_elapsed_sec)

    if not write_md:
        return None

    task_dir.mkdir(parents=True, exist_ok=True)
    md_lines = [f"# 任务报告：{task_name}\n\n生成时间：{now}\n"]
    by_prompt: dict[int, list[Result]] = defaultdict(list)
    for r in results:
        by_prompt[r.job.prompt_idx].append(r)
    for pidx in sorted(by_prompt):
        group = sorted(by_prompt[pidx], key=lambda x: x.job.draw_idx)
        md_lines.append(f"\n## 提示词 {pidx:02d}：{group[0].job.prompt}\n\n")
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

def run_jobs(client: OpenAI, jobs: list[Job], cfg: Config) -> tuple[list[Result], dict[str, float]]:
    results: list[Result] = []
    lock = threading.Lock()
    task_total: dict[str, int] = defaultdict(int)
    task_done: dict[str, int] = defaultdict(int)
    task_results: dict[str, list[Result]] = defaultdict(list)
    task_wall_start: dict[str, float] = {}
    task_wall_end: dict[str, float] = {}

    for job in jobs:
        task_total[job.task_name] += 1

    def execute(job: Job) -> Result:
        task_log = logging.getLogger(job.task_name)
        t0 = time.monotonic()
        with lock:
            if job.task_name not in task_wall_start:
                task_wall_start[job.task_name] = t0
        elapsed = 0.0
        try:
            paths = retry_call(client, job, cfg)
            elapsed = time.monotonic() - t0
            r = Result(job=job, saved_paths=paths, elapsed_sec=elapsed)
            task_log.info("✓ 完成  [%s]  → %s  耗时 %.1fs", job.key, paths[0].name, elapsed)
        except Exception as exc:
            elapsed = time.monotonic() - t0
            r = Result(job=job, saved_paths=[], elapsed_sec=elapsed, error=exc)
            task_log.error("✗ 失败  [%s]  耗时 %.1fs  原因：%s", job.key, elapsed, exc)
        with lock:
            task_wall_end[job.task_name] = max(task_wall_end.get(job.task_name, 0.0), t0 + elapsed)
        return r

    with ThreadPoolExecutor(max_workers=cfg.workers) as executor:
        futures = {executor.submit(execute, job): job for job in jobs}
        for future in as_completed(futures):
            result = future.result()
            task_name = result.job.task_name
            needs_task_report = False
            task_elapsed = 0.0
            with lock:
                results.append(result)
                task_results[task_name].append(result)
                task_done[task_name] += 1
                if task_done[task_name] == task_total[task_name]:
                    needs_task_report = True
                    task_elapsed = task_wall_end.get(task_name, 0.0) - task_wall_start.get(task_name, 0.0)
            if needs_task_report:
                write_task_report(task_results[task_name], task_name, result.job.task_output_dir, task_elapsed, write_md=cfg.write_report)

    elapsed_map = {n: task_wall_end.get(n, 0.0) - task_wall_start.get(n, 0.0) for n in task_wall_start}
    return results, elapsed_map


# ── Dry-run ───────────────────────────────────────────────────────────────────

def _dry_run(cfg: Config) -> None:
    if not cfg.tasks:
        log.warning("cfg.tasks 为空，无任务可执行")
        return

    jobs = build_job_list(cfg, Path(cfg.output_dir) / Path(__file__).stem / "dry_run", create_dirs=False)
    rounds = math.ceil(len(jobs) / cfg.workers)
    sep = "─" * 54

    print(f"\n{sep}")
    print("  配置摘要")
    print(sep)
    print(f"  模型：{cfg.model}")
    print(f"  quality：{cfg.quality}  size：{cfg.size}")
    print(f"  background：{cfg.background}  output_format：{cfg.output_format}")
    effective_dir = Path(cfg.output_dir) / Path(__file__).stem / "<YYYYMMDD_HHMMSS>"
    print(f"  workers：{cfg.workers}  超时：{cfg.request_timeout_sec}s  重试：{cfg.server_error_retries}")
    print(f"  输出目录：{effective_dir}")
    print(f"\n{sep}")
    print(f"  Job 清单（共 {len(jobs)} 个，预计 {rounds} 并发轮）")
    print(sep)
    for job in jobs:
        mode = "edit" if job.reference_images else "generate"
        snippet = job.prompt[:55] + ("…" if len(job.prompt) > 55 else "")
        print(f"  [{job.key}]  mode={mode}  prompt={snippet!r}")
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

    needs_output = cfg.log_to_file or cfg.write_report
    # max_retries=0：关闭 SDK 内置 HTTP 重试，统一由 retry_call() 控制
    client = OpenAI(api_key=api_key, timeout=cfg.request_timeout_sec, max_retries=0)
    run_dir = Path(cfg.output_dir) / Path(__file__).stem / datetime.now().strftime("%Y%m%d_%H%M%S")
    if needs_output:
        run_dir.mkdir(parents=True, exist_ok=True)
    run_t0 = time.monotonic()

    _log_fmt = logging.Formatter("%(asctime)s  %(levelname)-8s  %(message)s", datefmt="%H:%M:%S")
    if cfg.log_to_file:
        _log_path = run_dir / "summary_run.log"
        _fh = logging.FileHandler(_log_path, encoding="utf-8")
        _fh.setFormatter(_log_fmt)
        root = logging.getLogger()
        if not any(getattr(h, "baseFilename", None) == str(_log_path.resolve()) for h in root.handlers):
            root.addHandler(_fh)

    jobs = build_job_list(cfg, run_dir, create_dirs=needs_output)
    rounds = math.ceil(len(jobs) / cfg.workers)
    log.info(
        "模型：%s  quality：%s  size：%s  workers：%d  总 job：%d  预计 %d 轮%s",
        cfg.model, cfg.quality, cfg.size, cfg.workers, len(jobs), rounds,
        f"  输出：{run_dir}" if needs_output else "",
    )

    if cfg.log_to_file:
        for task in cfg.tasks:
            task_dir = run_dir / _safe_name(task.task_name)
            task_dir.mkdir(parents=True, exist_ok=True)
            _task_fh = logging.FileHandler(task_dir / "run.log", encoding="utf-8")
            _task_fh.setFormatter(_log_fmt)
            logging.getLogger(task.task_name).addHandler(_task_fh)

    results, task_elapsed = run_jobs(client, jobs, cfg)
    if cfg.write_report:
        write_report(results, run_dir)

    run_elapsed = time.monotonic() - run_t0
    succeeded = sum(1 for r in results if r.saved_paths)
    failed = len(results) - succeeded
    log.info("全部完成  成功 %d  失败 %d 个 job  总耗时 %.1fs", succeeded, failed, run_elapsed)
    for tn, te in task_elapsed.items():
        t_jobs = [r.elapsed_sec for r in results if r.job.task_name == tn and r.saved_paths]
        if t_jobs:
            log.info("  └ %s  墙钟 %.1fs  成功 %d 个 job  avg %.1fs", tn, te, len(t_jobs), sum(t_jobs) / len(t_jobs))
        else:
            log.info("  └ %s  墙钟 %.1fs  无成功 job", tn, te)

    if failed == len(results):
        sys.exit(1)


if __name__ == "__main__":
    main()
