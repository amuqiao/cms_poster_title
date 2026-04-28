"""
gpt-image-2 Responses API 批量图片生成工具

功能：
    - 通过 Responses API + image_generation 工具调用图像模型
    - 支持 Text-to-Image（纯文生图，action=generate）
    - 支持 Image Edit（参考图风格迁移，action=edit，自动推导）
    - revised_prompt 有则打印至日志（Responses API 特性）
    - 多提示词 × 多次抽卡，并发执行
    - 结构化输出：含任务级和汇总 report.md / run.log

依赖：
    Python 依赖：
        openai>=1.30.0（见 pyproject.toml）
        python-dotenv>=1.0.0（见 pyproject.toml）

配置方式：
    编辑脚本顶部 cfg = Config(...)，无需命令行参数。
    参考注释中的推荐配置预设和可选项说明。

输出：
    data/poc_responses_image/<YYYYMMDD_HHMMSS>/
    ├── summary_run.log     ← log_to_file=True 时生成
    ├── summary_report.md   ← write_report=True 时生成
    └── <task_name>/
        ├── run.log         ← 任务日志：该任务所有 job 结果
        ├── report.md       ← 任务报告
        └── p{pidx:02d}_d{didx:02d}_01_{image_model}.{ext}

运行方式：
    uv run scripts/poc_responses_image.py
    uv run scripts/poc_responses_image.py --help
    uv run scripts/poc_responses_image.py --dry-run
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
    # 可选："1024x1024"（正方形）| "1536x1024"（横版 3:2）| "1024x1536"（竖版 2:3）| "auto"

    quality: str
    # 可选："low"（~272 token）| "medium"（~1056 token，推荐）| "high"（~4160 token，交付）| "auto"

    background: str
    # 可选："auto" | "opaque" | "transparent"（transparent 须 Tier 3+ 账户 + png/webp）

    output_format: str
    # 可选："png"（支持透明）| "webp"（支持透明，更小）| "jpeg"（不支持透明）

    # ── 3. 运行参数（有合理默认值，通常不改）─────────────────────────────────
    workers: int = 4                    # 并发线程数，建议 2–8，不超过 10
    request_timeout_sec: float = 300.0  # 单次超时（秒），Responses API 含 LM 调用，建议 ≥180
    server_error_retries: int = 0       # 可重试失败重试次数；0=失败直接报错
    retry_backoff_sec: float = 2.0      # 首次重试等待秒数
    retry_backoff_factor: float = 2.0   # 退避倍数；第 n 次 = backoff_sec × factor^(n-1)
    log_to_file: bool = True   # False：只输出终端日志，不写 summary_run.log / run.log
    write_report: bool = True  # False：跳过写出 summary_report.md / report.md
    input_image_detail: str = "high"    # 参考图细节级别："low" | "high" | "auto"
    input_fidelity: str | None = None   # 仅 gpt-image-1/1.5 支持；gpt-image-2 留 None
    moderation: str | None = None       # 内容审核；None=不传，"auto"=开启

    # ── 4. API 凭证（配置一次，通常不改）─────────────────────────────────────
    api_key: str = ""                   # 留空则走 OPENAI_API_KEY 环境变量
    response_model: str = "gpt-4o"     # 外层语言模型，负责 prompt 理解与 tool 调用
    image_model: str = "gpt-image-2"   # 图像生成模型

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
    draws_per_prompt: int                                      # 每条提示词的抽卡次数，必须显式填写
    prompts: list[str] = field(default_factory=list)           # 提示词列表，每条独立抽卡
    reference_images: list[str] = field(default_factory=list)  # 参考图路径或 URL；有则走 edit


# ── Job / Result ──────────────────────────────────────────────────────────────

@dataclass
class Job:
    key: str                     # "{task_name}|p{pidx:02d}_d{didx:02d}"，唯一标识
    task_name: str
    prompt: str
    prompt_idx: int              # 提示词序号，用于报告分组
    draw_idx: int                # 抽卡序号（从 1 开始）
    reference_images: list[str]
    task_output_dir: Path


@dataclass
class Result:
    job: Job
    saved_paths: list[Path]      # 空列表表示此 job 失败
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
# 【标准输出】质量与速度平衡
# cfg = Config(
#     quality="medium", size="1024x1024", workers=4,
#     tasks=[...]
# )
#
# 【高质量交付】最终稿，token 消耗约 medium 的 4 倍，建议 workers=2
# cfg = Config(
#     quality="high", size="1024x1536", workers=2,
#     tasks=[...]
# )

cfg = Config(
    # ── 1. 任务（每次运行必改）────────────────────────────────────────────────
    tasks=[
        Task(
            task_name="示例_文生图",
            draws_per_prompt=1,
            prompts=[
                "A minimalist movie poster, dark background, single spotlight, bold white title text",
            ],
        ),
        # Task(
        #     task_name="示例_参考图编辑",
        #     draws_per_prompt=2,
        #     prompts=["Keep the layout, replace the title with glowing neon style"],
        #     reference_images=["./reference.png"],   # 本地路径或 HTTPS URL
        # ),
    ],
    # ── 2. 渲染参数（必填）───────────────────────────────────────────────────
    size="1024x1024",        # "1024x1024" | "1536x1024" | "1024x1536" | "auto"
    quality="medium",        # "low" | "medium" | "high" | "auto"
    background="opaque",     # "auto" | "opaque"（transparent 需 Tier 3+ 账户）
    output_format="png",     # "png" | "webp" | "jpeg"

    # ── 3. 运行参数（可选，不填走默认值）─────────────────────────────────────
    # workers=4,
    # request_timeout_sec=300.0,
    # input_image_detail="high",
    # input_fidelity=None,        # 仅 gpt-image-1/1.5 可设为 "high"
    # moderation=None,            # "auto" 开启内容审核

    # ── 4. API 凭证（可选，不填走环境变量 / 默认值）──────────────────────────
    # api_key="",
    # response_model="gpt-4o",    # 外层 LM：gpt-4o / gpt-4.1 / gpt-4o-mini
    # image_model="gpt-image-2",
)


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


# ── 核心 API 调用 ──────────────────────────────────────────────────────────────

def call_one(client: OpenAI, job: Job, cfg: Config) -> list[Path]:
    dim = job.key.split("|")[-1]
    ms = _model_safe(cfg.image_model)
    out_path = job.task_output_dir / f"{dim}_01_{ms}.{cfg.output_format}"

    content: list[dict] = [{"type": "input_text", "text": job.prompt}]
    for src in job.reference_images:
        content.append({
            "type": "input_image",
            "image_url": _image_to_data_url(src),
            "detail": cfg.input_image_detail,
        })

    tool: dict = {
        "type": "image_generation",
        "model": cfg.image_model,
        "action": "edit" if job.reference_images else "generate",
        "size": cfg.size,
        "quality": cfg.quality,
        "background": cfg.background,
        "output_format": cfg.output_format,
    }
    if cfg.input_fidelity:
        tool["input_fidelity"] = cfg.input_fidelity
    if cfg.moderation:
        tool["moderation"] = cfg.moderation

    logging.getLogger(job.task_name).info("→ 发送 prompt [%s]:\n%s", job.key, job.prompt.strip())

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
        log.info("← revised_prompt [%s]:\n%s", job.key, img_call.revised_prompt)
    if not getattr(img_call, "result", None):
        raise RuntimeError(f"image_generation_call.result 为空，output={response.output}")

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
    print(f"  response_model：{cfg.response_model}  image_model：{cfg.image_model}")
    print(f"  quality：{cfg.quality}  size：{cfg.size}")
    print(f"  background：{cfg.background}  output_format：{cfg.output_format}")
    print(f"  input_image_detail：{cfg.input_image_detail}  input_fidelity：{cfg.input_fidelity}")
    effective_dir = Path(cfg.output_dir) / Path(__file__).stem / "<YYYYMMDD_HHMMSS>"
    print(f"  workers：{cfg.workers}  超时：{cfg.request_timeout_sec}s  重试：{cfg.server_error_retries}")
    print(f"  输出目录：{effective_dir}")
    print(f"\n{sep}")
    print(f"  Job 清单（共 {len(jobs)} 个，预计 {rounds} 并发轮）")
    print(sep)
    for job in jobs:
        action = "edit" if job.reference_images else "generate"
        snippet = job.prompt[:55] + ("…" if len(job.prompt) > 55 else "")
        print(f"  [{job.key}]  action={action}  prompt={snippet!r}")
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
        "response_model：%s  image_model：%s  quality：%s  size：%s  workers：%d  总 job：%d  预计 %d 轮%s",
        cfg.response_model, cfg.image_model, cfg.quality, cfg.size, cfg.workers, len(jobs), rounds,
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
