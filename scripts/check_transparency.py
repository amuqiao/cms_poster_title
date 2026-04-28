"""
图片透明背景批量检查工具

功能：
    - 扫描目录、glob 表达式或文件路径中的图片（PNG / WEBP / GIF / TIFF 等）
    - 支持按后缀过滤；目录输入自动递归展开
    - 检测每张图片是否存在 alpha 通道及透明像素（alpha < 255）
    - 输出含透明度统计的 Markdown 报告

依赖：
    输入文件：
        cfg.tasks[*].input_paths  目录路径、glob 表达式或文件路径，如 ./output 或 ./output/**/*.png
        cfg.tasks[*].suffixes     后缀白名单，如 [".png", ".webp"]；空列表 = 所有图片类型
    Python 依赖：
        pillow>=10.0.0（见 pyproject.toml）

配置方式：
    编辑脚本顶部 cfg = Config(...)，无需命令行参数。

输出：
    output/check_transparency/<YYYYMMDD_HHMMSS>/
    ├── summary_run.log
    ├── summary_report.md
    └── <task_name>/
        ├── run.log
        └── report.md

运行方式：
    uv run scripts/check_transparency.py
    uv run scripts/check_transparency.py --help
    uv run scripts/check_transparency.py --dry-run
"""

import glob as glob_mod
import logging
import math
import sys
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from PIL import Image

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
    # ── 1. 任务（每次运行必改）
    tasks: list["Task"] = field(default_factory=list)
    output_dir: str = str(PROJECT_ROOT / "data")  # 自动指向项目根 data/，无需硬编码

    # ── 2. 运行参数（有合理默认值，通常不改）
    workers: int = 4
    log_to_file: bool = True   # False：只输出终端日志，不写 summary_run.log / run.log
    write_report: bool = True  # False：跳过写出 summary_report.md / report.md

    def __post_init__(self) -> None:
        assert 1 <= self.workers <= 10, "workers 必须在 1–10 之间"


@dataclass
class Task:
    task_name: str
    input_paths: list[str] = field(default_factory=list)  # 目录、glob 表达式或文件路径
    suffixes: list[str] = field(default_factory=list)      # 后缀白名单；空 = 所有图片类型


@dataclass
class Job:
    key: str            # "{task_name}|{image_path}"
    task_name: str
    image_path: Path
    task_output_dir: Path


@dataclass
class Result:
    job: Job
    saved_paths: list[Path]   # [image_path] 表示成功处理，[] 表示失败
    elapsed_sec: float = 0.0
    has_alpha: bool = False
    has_transparency: bool = False
    alpha_min: int = 255
    transparent_pct: float = 0.0
    error: Exception | None = None


cfg = Config(
    tasks=[
        Task(
            task_name="示例",
            input_paths=["/Users/admin/Downloads/Code/title/data/poc_title_gen/20260427_232207/When_Love_Walked_Away"],  # 目录（递归）、glob 或文件路径均可
            suffixes=[".png"],         # 只检查 PNG；空列表 = 所有图片类型
        ),
    ],
    log_to_file=False,   # 写 summary_run.log / run.log（默认开启）
    write_report=False,  # 写 summary_report.md / report.md（默认开启）
)


# ── 工具函数 ──────────────────────────────────────────────────────────────────

_IMAGE_SUFFIXES = frozenset({".png", ".webp", ".gif", ".tiff", ".tif", ".bmp"})


def _normalize_suffixes(raw: list[str]) -> frozenset[str]:
    """Normalize suffix list: add leading dot, lowercase, deduplicate."""
    return frozenset(
        s.lower() if s.startswith(".") else f".{s.lower()}" for s in raw
    ) if raw else _IMAGE_SUFFIXES


def _expand_paths(patterns: list[str], allowed: frozenset[str]) -> list[Path]:
    seen: set[Path] = set()
    result: list[Path] = []
    for pattern in patterns:
        p = Path(pattern)
        if p.is_dir():
            # Recursively collect all files with allowed suffixes
            candidates = sorted(f for f in p.rglob("*") if f.suffix.lower() in allowed)
        else:
            candidates = [Path(m) for m in sorted(glob_mod.glob(pattern, recursive=True))]
        for match in candidates:
            resolved = match.resolve()
            if resolved not in seen and match.is_file() and match.suffix.lower() in allowed:
                seen.add(resolved)
                result.append(match)
    return result


def _display_path(path: Path) -> str:
    try:
        return str(path.relative_to(Path.cwd()))
    except ValueError:
        return str(path)


# ── 核心检查函数 ──────────────────────────────────────────────────────────────

def check_one(job: Job) -> tuple[bool, bool, int, float]:
    """Returns (has_alpha, has_transparency, alpha_min, transparent_pct)."""
    img = Image.open(job.image_path)
    if img.mode in ("P", "PA"):
        img = img.convert("RGBA")
    if img.mode not in ("RGBA", "LA"):
        return False, False, 255, 0.0

    alpha = img.getchannel("A")
    lo, _ = alpha.getextrema()
    if lo == 255:
        return True, False, 255, 0.0

    hist = alpha.histogram()
    transparent_count = sum(hist[:255])
    total = sum(hist)
    transparent_pct = transparent_count / total * 100 if total else 0.0
    return True, True, lo, transparent_pct


# ── Job 构建 ──────────────────────────────────────────────────────────────────

def build_job_list(cfg: Config, run_dir: Path, create_dirs: bool = True) -> list[Job]:
    jobs: list[Job] = []
    for task in cfg.tasks:
        task_dir = run_dir / task.task_name
        if create_dirs:
            task_dir.mkdir(parents=True, exist_ok=True)
        allowed = _normalize_suffixes(task.suffixes)
        for image_path in _expand_paths(task.input_paths, allowed):
            jobs.append(Job(
                key=f"{task.task_name}|{image_path}",
                task_name=task.task_name,
                image_path=image_path,
                task_output_dir=task_dir,
            ))
    return jobs


# ── 报告写出 ──────────────────────────────────────────────────────────────────

def _result_row(r: Result) -> str:
    img = _display_path(r.job.image_path)
    if r.error:
        return f"| `{img}` | ✗ 失败 | — | — | — |"
    alpha_mark = "✓" if r.has_alpha else "✗"
    trans_mark = "✓" if r.has_transparency else "✗"
    alpha_min = str(r.alpha_min) if r.has_alpha else "—"
    pct = f"{r.transparent_pct:.1f}%" if r.has_alpha else "—"
    return f"| `{img}` | {alpha_mark} | {trans_mark} | {alpha_min} | {pct} |"


def write_task_report(
    results: list[Result],
    task_name: str,
    task_dir: Path,
    task_elapsed_sec: float = 0.0,
    write_md: bool = True,
) -> Path | None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    task_log = logging.getLogger(task_name)
    succeeded = sum(1 for r in results if r.saved_paths)
    with_alpha = sum(1 for r in results if r.saved_paths and r.has_alpha)
    with_trans = sum(1 for r in results if r.saved_paths and r.has_transparency)

    task_log.info("── 任务完成摘要 %s ──", task_name)
    task_log.info(
        "完成时间：%s  统计：%d 张，成功 %d，失败 %d，有 alpha %d，含透明 %d",
        now, len(results), succeeded, len(results) - succeeded, with_alpha, with_trans,
    )
    job_times = [r.elapsed_sec for r in results if r.saved_paths]
    if job_times:
        avg_t = sum(job_times) / len(job_times)
        task_log.info(
            "耗时统计  墙钟 %.1fs  成功 %d 张  avg %.3fs  min %.3fs  max %.3fs",
            task_elapsed_sec, len(job_times), avg_t, min(job_times), max(job_times),
        )
    else:
        task_log.info("耗时统计  墙钟 %.1fs  无成功处理", task_elapsed_sec)

    log.info(
        "✓ 任务完成  %s  成功 %d  失败 %d  含透明 %d  墙钟 %.1fs",
        task_name, succeeded, len(results) - succeeded, with_trans, task_elapsed_sec,
    )

    if not write_md:
        return None

    task_dir.mkdir(parents=True, exist_ok=True)
    md_lines = [
        f"# 任务报告：{task_name}\n\n",
        f"生成时间：{now}\n\n",
        "## 统计\n\n",
        f"- 总计：{len(results)} 张\n",
        f"- 成功处理：{succeeded} 张\n",
        f"- 有 alpha 通道：{with_alpha} 张\n",
        f"- 含透明像素：{with_trans} 张\n\n",
        "## 明细\n\n",
        "| 图片 | alpha 通道 | 含透明 | 最小 alpha | 透明占比 |\n",
        "|---|:---:|:---:|---:|---:|\n",
    ]
    for r in sorted(results, key=lambda x: x.job.image_path):
        md_lines.append(_result_row(r) + "\n")

    report_path = task_dir / "report.md"
    report_path.write_text("".join(md_lines), encoding="utf-8")
    return report_path


def write_report(results: list[Result], run_dir: Path) -> Path:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    succeeded = sum(1 for r in results if r.saved_paths)
    failed = len(results) - succeeded
    with_alpha = sum(1 for r in results if r.saved_paths and r.has_alpha)
    with_trans = sum(1 for r in results if r.saved_paths and r.has_transparency)

    lines = [
        "# 全局透明度检查报告\n\n",
        f"生成时间：{now}\n\n",
        f"总计：{len(results)} 张，成功 {succeeded}，失败 {failed}，"
        f"有 alpha 通道 {with_alpha}，含透明像素 {with_trans}\n\n",
        "| 图片 | alpha 通道 | 含透明 | 最小 alpha | 透明占比 |\n",
        "|---|:---:|:---:|---:|---:|\n",
    ]
    for r in sorted(results, key=lambda x: x.job.image_path):
        lines.append(_result_row(r) + "\n")

    report_path = run_dir / "summary_report.md"
    report_path.write_text("".join(lines), encoding="utf-8")
    log.info("✓ 汇总报告已写出  %s", report_path)
    return report_path


# ── 并发执行 ──────────────────────────────────────────────────────────────────

def run_jobs(jobs: list[Job], cfg: Config) -> tuple[list[Result], dict[str, float]]:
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
            has_alpha, has_trans, alpha_min, pct = check_one(job)
            elapsed = time.monotonic() - t0
            r = Result(
                job=job,
                saved_paths=[job.image_path],
                elapsed_sec=elapsed,
                has_alpha=has_alpha,
                has_transparency=has_trans,
                alpha_min=alpha_min,
                transparent_pct=pct,
            )
            status = "含透明" if has_trans else ("有alpha" if has_alpha else "不透明")
            task_log.info(
                "✓ 完成  [%s]  %s  α_min=%d  透明占比=%.1f%%  耗时 %.3fs",
                job.image_path.name, status, alpha_min, pct, elapsed,
            )
        except Exception as exc:
            elapsed = time.monotonic() - t0
            r = Result(job=job, saved_paths=[], elapsed_sec=elapsed, error=exc)
            task_log.error("✗ 失败  [%s]  耗时 %.3fs  原因：%s", job.image_path.name, elapsed, exc)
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
                    task_elapsed = (
                        task_wall_end.get(task_name, 0.0) - task_wall_start.get(task_name, 0.0)
                    )
            if needs_task_report:
                write_task_report(
                    task_results[task_name], task_name, result.job.task_output_dir, task_elapsed,
                    write_md=cfg.write_report,
                )

    elapsed_map = {
        n: task_wall_end.get(n, 0.0) - task_wall_start.get(n, 0.0) for n in task_wall_start
    }
    return results, elapsed_map


# ── Dry-run ───────────────────────────────────────────────────────────────────

def _dry_run(cfg: Config) -> None:
    if not cfg.tasks:
        log.warning("cfg.tasks 为空，无任务可执行")
        return

    jobs = build_job_list(
        cfg, Path(cfg.output_dir) / Path(__file__).stem / "dry_run", create_dirs=False,
    )
    if not jobs:
        log.warning("未找到匹配的图片文件，请检查 cfg.tasks[*].input_paths")
        return

    rounds = math.ceil(len(jobs) / cfg.workers)
    sep = "─" * 54

    print(f"\n{sep}")
    print("  配置摘要")
    print(sep)
    print(f"  workers：{cfg.workers}")
    effective_dir = Path(cfg.output_dir) / Path(__file__).stem / "<YYYYMMDD_HHMMSS>"
    print(f"  输出目录：{effective_dir}")
    print(f"\n{sep}")
    print(f"  Job 清单（共 {len(jobs)} 张，预计 {rounds} 并发轮）")
    print(sep)
    for task in cfg.tasks:
        allowed = _normalize_suffixes(task.suffixes)
        suffix_label = " ".join(sorted(allowed))
        print(f"  任务 [{task.task_name}]  后缀：{suffix_label}")
        for job in jobs:
            if job.task_name == task.task_name:
                print(f"    {_display_path(job.image_path)}")
    print()


# ── main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    if "--help" in sys.argv:
        print(__doc__)
        return

    if "--dry-run" in sys.argv:
        _dry_run(cfg)
        return

    if not cfg.tasks:
        log.error("cfg.tasks 为空，请至少配置一个任务")
        sys.exit(1)

    needs_output = cfg.log_to_file or cfg.write_report
    run_dir = (
        Path(cfg.output_dir) / Path(__file__).stem / datetime.now().strftime("%Y%m%d_%H%M%S")
    )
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
    if not jobs:
        log.error("未找到匹配的图片文件，请检查 cfg.tasks[*].input_paths")
        sys.exit(1)

    rounds = math.ceil(len(jobs) / cfg.workers)
    log.info(
        "workers：%d  总图片：%d  预计 %d 轮%s",
        cfg.workers, len(jobs), rounds,
        f"  输出：{run_dir}" if needs_output else "",
    )

    if cfg.log_to_file:
        for task in cfg.tasks:
            task_dir = run_dir / task.task_name
            task_dir.mkdir(parents=True, exist_ok=True)
            _task_fh = logging.FileHandler(task_dir / "run.log", encoding="utf-8")
            _task_fh.setFormatter(_log_fmt)
            logging.getLogger(task.task_name).addHandler(_task_fh)

    results, task_elapsed = run_jobs(jobs, cfg)
    if cfg.write_report:
        write_report(results, run_dir)

    run_elapsed = time.monotonic() - run_t0
    succeeded = sum(1 for r in results if r.saved_paths)
    failed = len(results) - succeeded
    with_trans = sum(1 for r in results if r.saved_paths and r.has_transparency)
    log.info(
        "全部完成  成功 %d  失败 %d  含透明 %d  总耗时 %.1fs",
        succeeded, failed, with_trans, run_elapsed,
    )
    for tn, te in task_elapsed.items():
        t_jobs = [r.elapsed_sec for r in results if r.job.task_name == tn and r.saved_paths]
        if t_jobs:
            log.info(
                "  └ %s  墙钟 %.1fs  成功 %d 张  avg %.3fs",
                tn, te, len(t_jobs), sum(t_jobs) / len(t_jobs),
            )
        else:
            log.info("  └ %s  墙钟 %.1fs  无成功处理", tn, te)

    if failed == len(results):
        sys.exit(1)


if __name__ == "__main__":
    main()
