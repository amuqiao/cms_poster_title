"""
海报标题合成

功能：
    - 将透明背景标题图叠加到海报指定区域，输出合成 JPG
    - 标题缩放至海报宽度指定比例，水平居中，距底部偏移可配置
    - 支持批量：一张海报 × 多张标题，或多任务并发

依赖：
    Python 依赖：
        Pillow>=10.0（见 pyproject.toml）

配置方式：
    编辑脚本顶部 cfg = Config(...)：
        tasks                      — 每个 Task 对应一组（海报来源, 标题来源）
        title_width_ratio          — 标题缩放后宽度占海报宽度的比例，建议 0.80～0.92
        title_bottom_offset_ratio  — 标题底部距海报底部的距离占海报高度的比例，建议 0.08～0.15

输出：
    data/composite/<YYYYMMDD_HHMMSS>/
    ├── summary_run.log     （log_to_file=True 时生成）
    ├── summary_report.md   （write_report=True 时生成）
    └── <task_name>/
        ├── run.log
        ├── report.md
        └── <poster_stem>_<title_stem>.jpg

运行方式：
    uv run scripts/composite.py [--help] [--dry-run]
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
    # title_width_ratio：标题缩放后宽度占海报宽度的比例；建议 0.80～0.92
    title_width_ratio: float
    # title_bottom_offset_ratio：标题底部距海报底部的距离占海报高度的比例；建议 0.08～0.15
    title_bottom_offset_ratio: float

    # ── 3. 运行参数
    workers: int = 4
    log_to_file: bool = True
    write_report: bool = True


@dataclass
class Task:
    task_name: str      # 用于目录名，禁止含路径分隔符
    poster_source: str  # 单张海报文件路径或海报目录路径
    title_source: str   # 透明标题 PNG 文件路径或目录路径


cfg = Config(
    tasks=[
        Task(
            task_name="When_Love_Walked_Away",
            # poster_source：单张海报文件的绝对路径，或海报图片所在目录的绝对路径
            poster_source="/Users/admin/Downloads/Code/title/data/海报封面/When_Love_Walked_Away.jpg",
            # title_source：透明标题 PNG 文件的绝对路径，或标题 PNG 所在目录的绝对路径
            title_source="/Users/admin/Downloads/Code/title/data/bg_remove/20260428_145248/When_Love_Walked_Away",
        ),
        Task(
            task_name="True_Heiress_Never_Lies",
            # poster_source：单张海报文件的绝对路径，或海报图片所在目录的绝对路径
            poster_source="/Users/admin/Downloads/Code/title/data/海报封面/True_Heiress_Never_Lies.jpg",
            # title_source：透明标题 PNG 文件的绝对路径，或标题 PNG 所在目录的绝对路径
            title_source="/Users/admin/Downloads/Code/title/data/bg_remove/20260428_145248/True_Heiress_Never_Lies",
        ),
        Task(
            task_name="Silent_Heart_Stolen_Love",
            # poster_source：单张海报文件的绝对路径，或海报图片所在目录的绝对路径
            poster_source="/Users/admin/Downloads/Code/title/data/海报封面/Silent_Heart_Stolen_Love.jpg",
            # title_source：透明标题 PNG 文件的绝对路径，或标题 PNG 所在目录的绝对路径
            title_source="/Users/admin/Downloads/Code/title/data/bg_remove/20260428_145248/Silent_Heart_Stolen_Love",
        ),
    ],
    # 标题宽度占海报宽度的比例（0.80～0.92）
    title_width_ratio=0.88,
    # 标题底部距海报底部的距离占海报高度的比例（0.08～0.15）
    title_bottom_offset_ratio=0.10,
)


@dataclass
class Job:
    key: str               # "{task_name}|{poster_stem}|{title_stem}"
    task_name: str
    poster_path: Path
    title_path: Path
    task_output_dir: Path


@dataclass
class Result:
    job: Job
    saved_paths: list[Path]
    error: Exception | None = None


_POSTER_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp"})
_TITLE_EXTS = frozenset({".png"})


def expand_posters(source: str) -> list[Path]:
    p = Path(source)
    if p.is_dir():
        return sorted(f for f in p.iterdir() if f.suffix.lower() in _POSTER_EXTS)
    if p.is_file():
        return [p]
    log.warning("海报路径不存在，跳过：%s", source)
    return []


def expand_titles(source: str) -> list[Path]:
    p = Path(source)
    if p.is_dir():
        return sorted(f for f in p.iterdir() if f.suffix.lower() in _TITLE_EXTS)
    if p.is_file():
        return [p]
    log.warning("标题路径不存在，跳过：%s", source)
    return []


def composite_title(
    poster_data: bytes,
    title_data: bytes,
    width_ratio: float,
    bottom_offset_ratio: float,
) -> bytes:
    poster = Image.open(io.BytesIO(poster_data)).convert("RGBA")
    title = Image.open(io.BytesIO(title_data)).convert("RGBA")

    pw, ph = poster.size
    new_w = int(pw * width_ratio)
    new_h = int(title.height * new_w / title.width)
    title_scaled = title.resize((new_w, new_h), Image.LANCZOS)

    x = (pw - new_w) // 2
    y = max(0, ph - new_h - int(ph * bottom_offset_ratio))

    canvas = poster.copy()
    canvas.alpha_composite(title_scaled, dest=(x, y))

    buf = io.BytesIO()
    canvas.convert("RGB").save(buf, format="JPEG", quality=95)
    return buf.getvalue()


def call_one(job: Job, cfg: Config) -> list[Path]:
    poster_data = job.poster_path.read_bytes()
    title_data = job.title_path.read_bytes()
    result_data = composite_title(
        poster_data, title_data,
        cfg.title_width_ratio, cfg.title_bottom_offset_ratio,
    )
    fname = f"{job.poster_path.stem}_{job.title_path.stem}.jpg"
    out_path = job.task_output_dir / fname
    out_path.write_bytes(result_data)
    return [out_path]


def build_job_list(cfg: Config, run_dir: Path, *, create_dirs: bool) -> list[Job]:
    jobs: list[Job] = []
    for task in cfg.tasks:
        task_dir = run_dir / task.task_name
        if create_dirs:
            task_dir.mkdir(parents=True, exist_ok=True)
        posters = expand_posters(task.poster_source)
        titles = expand_titles(task.title_source)
        for poster in posters:
            for title in titles:
                jobs.append(Job(
                    key=f"{task.task_name}|{poster.stem}|{title.stem}",
                    task_name=task.task_name,
                    poster_path=poster,
                    title_path=title,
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
        lines.append(f"## {r.job.poster_path.stem} + {r.job.title_path.stem}\n\n")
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
        "# 海报标题合成汇总\n\n",
        f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n",
        "| 任务 | 海报 | 标题 | 状态 |\n",
        "|---|---|---|---|\n",
    ]
    for r in results:
        status = f"✓ `{r.saved_paths[-1].name}`" if r.saved_paths else f"✗ {r.error}"
        lines.append(
            f"| {r.job.task_name} | `{r.job.poster_path.stem}` | `{r.job.title_path.stem}` | {status} |\n"
        )
    report_path.write_text("".join(lines), encoding="utf-8")
    return report_path


def run_jobs(jobs: list[Job], cfg: Config) -> list[Result]:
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
            saved = call_one(job, cfg)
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
                    name, wall, success, len(t_results), avg,
                    min(times, default=0.0), max(times, default=0.0),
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
    log.info("=== DRY RUN ===")
    log.info(
        "workers=%d  title_width_ratio=%.2f  title_bottom_offset_ratio=%.2f",
        cfg.workers, cfg.title_width_ratio, cfg.title_bottom_offset_ratio,
    )
    run_dir = Path(cfg.output_dir) / Path(__file__).stem / "dry_run"
    jobs = build_job_list(cfg, run_dir, create_dirs=False)
    if not jobs:
        log.warning("展开后无有效任务，请检查 tasks[].poster_source 和 title_source")
        sys.exit(0)
    log.info("共 %d 个 job：", len(jobs))
    for j in jobs:
        log.info("  [%s]  海报=%s  标题=%s", j.key, j.poster_path.name, j.title_path.name)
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
        log.error("展开后无有效任务，请检查 tasks[].poster_source 和 title_source")
        sys.exit(1)

    log.info(
        "workers=%d  title_width_ratio=%.2f  title_bottom_offset_ratio=%.2f  总 job 数=%d",
        cfg.workers, cfg.title_width_ratio, cfg.title_bottom_offset_ratio, len(jobs),
    )
    if needs_output:
        log.info("输出目录：%s", run_dir)

    if cfg.log_to_file:
        for task in cfg.tasks:
            task_dir = run_dir / task.task_name
            task_fh = logging.FileHandler(task_dir / "run.log", encoding="utf-8")
            task_fh.setFormatter(logging.Formatter("%(asctime)s  %(levelname)-8s  %(message)s", datefmt="%H:%M:%S"))
            logging.getLogger().addHandler(task_fh)

    results = run_jobs(jobs, cfg)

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
