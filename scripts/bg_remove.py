"""
标题图透明背景批量处理

功能：
    - 对指定图片（文件路径或目录）批量移除背景，输出带 alpha 通道的透明 PNG
    - chroma_key：色键抠图，适配纯色背景（绿幕等），边缘精确
    - rembg：AI 模型抠图，适合复杂背景

依赖：
    Python 依赖：
        Pillow>=10.0（见 pyproject.toml）
        numpy>=1.24（见 pyproject.toml）
        rembg>=2.0（method="rembg" 时需要，见 pyproject.toml）

配置方式：
    编辑脚本顶部 cfg = Config(...)：
        tasks   — 每个 Task 对应一个图片来源（文件路径或目录路径）
        method  — 必填，选择抠图方式："chroma_key" 或 "rembg"

输出：
    data/bg_remove/<YYYYMMDD_HHMMSS>/
    ├── summary_run.log     （log_to_file=True 时生成）
    ├── summary_report.md   （write_report=True 时生成）
    └── <task_name>/
        ├── run.log
        ├── report.md
        ├── <stem>_step01_<method>.png   （save_steps=True 时生成，每步一张）
        └── <stem>_nobg_<method>.png     （save_steps=False 时只保存最终结果）

运行方式：
    uv run scripts/bg_remove.py [--help] [--dry-run]
"""

import io
import logging
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@dataclass(kw_only=True)
class Config:
    # ── 1. 任务
    tasks: list["Task"] = field(default_factory=list)
    output_dir: str = str(PROJECT_ROOT / "data")

    # ── 2. 业务参数（无默认值，每次必填）
    # 每个 Step 按顺序依次执行，前一步输出作为下一步输入
    # 所有方法参数定义在 Step 中，Step 是完整的参数快照，无需对照 Config
    # 每个 Step 按顺序依次执行，前一步输出作为下一步输入
    # 所有方法参数定义在 Step 中，Step 是完整的参数快照，无需对照 Config
    # "chroma_key"      — 色键抠图，需手动指定 chroma_key_color，适合背景为纯色的绿幕
    # "auto_chroma_key" — 色键抠图，自动从四角采样背景色，适合 AI 生成的偏色绿幕；推荐优先使用
    # "rembg"           — AI 模型抠图，适合复杂背景；对浅色文字效果较差
    # "spill_suppress"  — 绿色溢出抑制，修正半透明边缘的绿色偏色；须在 chroma_key 之后执行
    steps: list["Step"]

    # ── 3. 运行参数
    workers: int = 4
    log_to_file: bool = True
    write_report: bool = True
    # True：每个步骤单独保存，文件名含步骤序号，方便逐步对比效果
    save_steps: bool = False


@dataclass
class Task:
    task_name: str  # 用于目录名，禁止含路径分隔符
    source: str     # 文件路径或目录路径


@dataclass
class ChromaKeyStep:
    # chroma_key_color 须与生成脚本的背景色一致
    chroma_key_color: tuple[int, int, int]
    # threshold_low 以下完全透明（背景核心区）；调小可减少文字边缘被误抠
    threshold_low: int
    # threshold_high 以上完全不透明（文字核心区）；调小可收紧 transition zone、减少绿色溢出面积
    threshold_high: int
    method: str = field(default="chroma_key", init=False, repr=False)


@dataclass
class RembgStep:
    # 可选：u2net | u2netp | isnet-general-use | birefnet-general
    rembg_model: str
    method: str = field(default="rembg", init=False, repr=False)


@dataclass
class SpillSuppressStep:
    # G > R×ratio 且 G > B×ratio 时触发；调小更激进（减少残留），调大更保守（保护含绿色调内容）
    green_ratio: float
    method: str = field(default="spill_suppress", init=False, repr=False)


@dataclass
class AutoChromaKeyStep:
    # transition_span：背景临界到前景完全不透明的过渡距离；调大边缘更柔和，调小边缘更硬；建议 20～40
    transition_span: int
    # 每角采样 corner_n×corner_n 像素块，推算背景色和背景方差
    corner_n: int = 10
    method: str = field(default="auto_chroma_key", init=False, repr=False)


# 联合类型别名，用于 Config.steps 类型注解和 isinstance 校验
Step = ChromaKeyStep | RembgStep | SpillSuppressStep | AutoChromaKeyStep


cfg = Config(
    tasks=[
        # Task(task_name="封面", source="/Users/admin/Downloads/Code/title/data/绿色背景标题图集/保加利亚"),

        Task(task_name="Silent_Heart_Stolen_Love", source="/Users/admin/Downloads/Code/title/data/poc_title_gen/20260428_143233/Silent_Heart_Stolen_Love"),
        Task(task_name="True_Heiress_Never_Lies", source="/Users/admin/Downloads/Code/title/data/poc_title_gen/20260428_143233/True_Heiress_Never_Lies"),
        Task(task_name="When_Love_Walked_Away", source="/Users/admin/Downloads/Code/title/data/poc_title_gen/20260428_143233/When_Love_Walked_Away"),
    ],
    steps=[
        # AutoChromaKeyStep 自动采样四角背景色和背景方差，无需手动指定颜色和阈值
        # transition_span：过渡区宽度（建议 20～40），值越大边缘越柔和
        AutoChromaKeyStep(transition_span=25),
        SpillSuppressStep(green_ratio=1.05),
    ],
)


@dataclass
class Job:
    key: str            # "{task_name}|{img_stem}"
    task_name: str
    img_path: Path
    task_output_dir: Path


@dataclass
class Result:
    job: Job
    saved_paths: list[Path]
    error: Exception | None = None


_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp"})


def expand_source(source: str) -> list[Path]:
    p = Path(source)
    if p.is_dir():
        paths = sorted(f for f in p.iterdir() if f.suffix.lower() in _IMAGE_EXTS)
    elif p.is_file():
        paths = [p]
    else:
        log.warning("路径不存在，跳过：%s", source)
        return []
    return [f for f in paths if not f.stem.endswith("_nobg")]


def sample_bg_color(data: bytes, corner_n: int = 10) -> tuple[tuple[int, int, int], int]:
    """从四角采样推算背景色均值和 threshold_low。

    threshold_low = 角点最大偏差 + 5px 缓冲，保证所有角点像素落入完全透明区。
    """
    arr = np.array(Image.open(io.BytesIO(data)).convert("RGB"), dtype=np.float32)
    h, w = arr.shape[:2]
    n = min(corner_n, h, w)
    patches = [arr[:n, :n], arr[:n, -n:], arr[-n:, :n], arr[-n:, -n:]]
    samples = np.concatenate([p.reshape(-1, 3) for p in patches])
    mean = samples.mean(axis=0)
    dists = np.sqrt(((samples - mean) ** 2).sum(axis=1))
    threshold_low = int(dists.max()) + 5
    key = (int(round(mean[0])), int(round(mean[1])), int(round(mean[2])))
    return key, threshold_low


def chroma_key_remove(
    data: bytes,
    key_color: tuple[int, int, int],
    threshold_low: int,
    threshold_high: int,
) -> bytes:
    img = Image.open(io.BytesIO(data)).convert("RGBA")
    arr = np.array(img, dtype=np.float32)
    diff = np.sqrt(
        (arr[..., 0] - key_color[0]) ** 2
        + (arr[..., 1] - key_color[1]) ** 2
        + (arr[..., 2] - key_color[2]) ** 2
    )
    span = max(threshold_high - threshold_low, 1)
    alpha = np.clip((diff - threshold_low) / span * 255, 0, 255).astype(np.uint8)
    result = arr.copy().astype(np.uint8)
    result[..., 3] = alpha
    buf = io.BytesIO()
    Image.fromarray(result, "RGBA").save(buf, format="PNG")
    return buf.getvalue()


def spill_suppress(data: bytes, green_ratio: float = 1.3) -> bytes:
    img = Image.open(io.BytesIO(data)).convert("RGBA")
    arr = np.array(img, dtype=np.float32)
    # 半透明边缘像素（chroma_key transition zone 产生的绿色偏色）
    edge_mask = (arr[..., 3] > 0) & (arr[..., 3] < 255)
    # 全不透明但绿色偏高的像素（边缘处被判为完全不透明却仍带绿色分量）
    opaque_green_mask = (
        (arr[..., 3] == 255)
        & (arr[..., 1] > arr[..., 0] * green_ratio)
        & (arr[..., 1] > arr[..., 2] * green_ratio)
    )
    mask = edge_mask | opaque_green_mask
    arr[mask, 1] = np.minimum(arr[mask, 1], (arr[mask, 0] + arr[mask, 2]) / 2)
    buf = io.BytesIO()
    Image.fromarray(arr.astype(np.uint8), "RGBA").save(buf, format="PNG")
    return buf.getvalue()


def call_one(session, job: Job, cfg: Config) -> list[Path]:
    data = job.img_path.read_bytes()
    saved: list[Path] = []
    total = len(cfg.steps)

    for i, step in enumerate(cfg.steps, start=1):
        if isinstance(step, ChromaKeyStep):
            data = chroma_key_remove(data, step.chroma_key_color, step.threshold_low, step.threshold_high)
        elif isinstance(step, AutoChromaKeyStep):
            key_color, auto_low = sample_bg_color(data, step.corner_n)
            data = chroma_key_remove(data, key_color, auto_low, auto_low + step.transition_span)
        elif isinstance(step, SpillSuppressStep):
            data = spill_suppress(data, green_ratio=step.green_ratio)
        elif isinstance(step, RembgStep):
            from rembg import remove
            data = remove(data, session=session)

        is_last = i == total
        if cfg.save_steps or is_last:
            if cfg.save_steps:
                fname = f"{job.img_path.stem}_step{i:02d}_{step.method}.png"
            else:
                pipeline = "+".join(s.method for s in cfg.steps)
                fname = f"{job.img_path.stem}_nobg_{pipeline}.png"
            out_path = job.task_output_dir / fname
            out_path.write_bytes(data)
            saved.append(out_path)

    return saved


def build_job_list(cfg: Config, run_dir: Path, *, create_dirs: bool) -> list[Job]:
    jobs: list[Job] = []
    for task in cfg.tasks:
        task_dir = run_dir / task.task_name
        if create_dirs:
            task_dir.mkdir(parents=True, exist_ok=True)
        for img_path in expand_source(task.source):
            jobs.append(Job(
                key=f"{task.task_name}|{img_path.stem}",
                task_name=task.task_name,
                img_path=img_path,
                task_output_dir=task_dir,
            ))
    return jobs


def write_task_report(
    results: list[Result],
    task_name: str,
    task_dir: Path,
    task_elapsed_sec: float = 0.0,
    write_md: bool = True,
) -> Path | None:
    if not write_md:
        return None
    report_path = task_dir / "report.md"
    lines = [
        f"# 任务报告：{task_name}\n\n",
        f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n",
    ]
    for r in (r for r in results if r.job.task_name == task_name):
        stem = r.job.img_path.stem
        lines.append(f"## 图片：{stem}\n\n")
        if r.saved_paths:
            fname = r.saved_paths[-1].name
            lines.append(f"![{fname}]({fname})\n\n")
        else:
            lines.append(f"_生成失败：{r.error}_\n\n")
    report_path.write_text("".join(lines), encoding="utf-8")
    return report_path


def write_report(results: list[Result], run_dir: Path) -> Path:
    report_path = run_dir / "summary_report.md"
    lines = [
        "# 透明背景处理汇总\n\n",
        f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n",
        "| 任务 | 图片 | 状态 |\n",
        "|---|---|---|\n",
    ]
    for r in results:
        status = f"✓ `{r.saved_paths[-1].name}`" if r.saved_paths else f"✗ {r.error}"
        lines.append(f"| {r.job.task_name} | `{r.job.img_path.stem}` | {status} |\n")
    report_path.write_text("".join(lines), encoding="utf-8")
    return report_path


def run_jobs(session, jobs: list[Job], cfg: Config) -> list[Result]:
    task_names = list(dict.fromkeys(j.task_name for j in jobs))
    task_jobs: dict[str, list[Job]] = {n: [j for j in jobs if j.task_name == n] for n in task_names}
    task_start: dict[str, float] = {}
    task_results: dict[str, list[Result]] = {n: [] for n in task_names}
    task_done: dict[str, int] = {n: 0 for n in task_names}
    job_elapsed: dict[str, float] = {}
    lock = threading.Lock()

    def execute(job: Job) -> Result:
        with lock:
            task_start.setdefault(job.task_name, time.monotonic())
        t0 = time.monotonic()
        try:
            saved = call_one(session, job, cfg)
            elapsed = time.monotonic() - t0
            job_elapsed[job.key] = elapsed
            log.info("✓ 完成  [%s]  → %s  耗时 %.1fs", job.key, saved[-1].name, elapsed)
            return Result(job=job, saved_paths=saved)
        except Exception as exc:
            elapsed = time.monotonic() - t0
            job_elapsed[job.key] = elapsed
            log.error("✗ 失败  [%s]  耗时 %.1fs  原因：%s", job.key, elapsed, exc)
            return Result(job=job, saved_paths=[], error=exc)

    results: list[Result] = []
    with ThreadPoolExecutor(max_workers=cfg.workers) as executor:
        future_to_job = {executor.submit(execute, j): j for j in jobs}
        for future in as_completed(future_to_job):
            result = future.result()
            results.append(result)
            name = result.job.task_name
            task_results[name].append(result)
            task_done[name] += 1

            if task_done[name] == len(task_jobs[name]):
                wall = time.monotonic() - task_start[name]
                t_results = task_results[name]
                times = [job_elapsed[j.key] for j in task_jobs[name] if j.key in job_elapsed]
                avg = sum(times) / len(times) if times else 0.0
                success = sum(1 for r in t_results if r.saved_paths)
                log.info(
                    "任务完成 [%s]  墙钟 %.1fs  成功 %d/%d  avg %.1fs  min %.1fs  max %.1fs",
                    name, wall, success, len(t_results), avg, min(times, default=0.0), max(times, default=0.0),
                )
                write_task_report(
                    t_results, name, result.job.task_output_dir,
                    wall, write_md=cfg.write_report,
                )
    return results


def _dry_run(cfg: Config) -> None:
    if not cfg.tasks:
        log.warning("cfg.tasks 为空，无任务可执行")
        sys.exit(0)
    invalid = [s for s in cfg.steps if not isinstance(s, (ChromaKeyStep, AutoChromaKeyStep, RembgStep, SpillSuppressStep))]
    if not cfg.steps or invalid:
        log.error("steps 包含未知 Step 类型：%s", invalid)
        sys.exit(1)
    log.info("=== DRY RUN ===")
    log.info("workers=%d  save_steps=%s", cfg.workers, cfg.save_steps)
    for i, s in enumerate(cfg.steps, start=1):
        log.info("  step%02d  %s", i, s)
    run_dir = Path(cfg.output_dir) / Path(__file__).stem / "dry_run"
    jobs = build_job_list(cfg, run_dir, create_dirs=False)
    if not jobs:
        log.warning("展开后无有效图片，请检查 tasks[].source")
        sys.exit(0)
    log.info("共 %d 个 job：", len(jobs))
    for j in jobs:
        log.info("  [%s]  %s", j.key, j.img_path)
    rounds = (len(jobs) + cfg.workers - 1) // cfg.workers
    log.info("并发轮次（估算）：%d 轮 × %d workers", rounds, cfg.workers)


def main() -> None:
    if "--help" in sys.argv:
        print(__doc__)
        sys.exit(0)
    if "--dry-run" in sys.argv:
        _dry_run(cfg)
        sys.exit(0)

    if not cfg.tasks:
        log.error("cfg.tasks 为空，请配置至少一个 Task")
        sys.exit(1)
    invalid = [s for s in cfg.steps if not isinstance(s, (ChromaKeyStep, AutoChromaKeyStep, RembgStep, SpillSuppressStep))]
    if not cfg.steps or invalid:
        log.error("steps 包含未知 Step 类型：%s", invalid)
        sys.exit(1)

    needs_output = cfg.log_to_file or cfg.write_report
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = Path(cfg.output_dir) / Path(__file__).stem / timestamp
    if needs_output:
        run_dir.mkdir(parents=True, exist_ok=True)
    run_t0 = time.monotonic()

    if cfg.log_to_file:
        fh = logging.FileHandler(run_dir / "summary_run.log", encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s  %(levelname)-8s  %(message)s", datefmt="%H:%M:%S"))
        logging.getLogger().addHandler(fh)

    jobs = build_job_list(cfg, run_dir, create_dirs=needs_output)
    if not jobs:
        log.error("展开后无有效图片，请检查 tasks[].source")
        sys.exit(1)

    log.info("workers=%d  save_steps=%s  总 job 数=%d", cfg.workers, cfg.save_steps, len(jobs))
    for i, s in enumerate(cfg.steps, start=1):
        log.info("  step%02d  %s", i, s)
    if needs_output:
        log.info("输出目录：%s", run_dir)

    if cfg.log_to_file:
        for task in cfg.tasks:
            task_dir = run_dir / task.task_name
            task_fh = logging.FileHandler(task_dir / "run.log", encoding="utf-8")
            task_fh.setFormatter(logging.Formatter("%(asctime)s  %(levelname)-8s  %(message)s", datefmt="%H:%M:%S"))
            logging.getLogger().addHandler(task_fh)

    session = None
    rembg_steps = [s for s in cfg.steps if isinstance(s, RembgStep)]
    if rembg_steps:
        from rembg import new_session
        # 多个 rembg step 共用同一 session（取第一个 step 的 model）
        model = rembg_steps[0].rembg_model
        log.info("加载 rembg 模型：%s", model)
        session = new_session(model)

    results = run_jobs(session, jobs, cfg)

    if cfg.write_report:
        write_report(results, run_dir)

    total = len(results)
    success = sum(1 for r in results if r.saved_paths)
    fail = total - success
    elapsed = time.monotonic() - run_t0
    log.info("全部完成  成功 %d  失败 %d  总耗时 %.1fs", success, fail, elapsed)

    task_names = list(dict.fromkeys(j.task_name for j in jobs))
    for name in task_names:
        t_results = [r for r in results if r.job.task_name == name]
        t_success = sum(1 for r in t_results if r.saved_paths)
        log.info("  └ %s  成功 %d/%d", name, t_success, len(t_results))

    if fail == total:
        sys.exit(1)


if __name__ == "__main__":
    main()
