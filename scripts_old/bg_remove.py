"""
标题图透明背景处理

功能：
    对已生成的标题图批量进行背景移除，输出带 alpha 通道的透明 PNG。
    - CONFIG 支持指定图片路径列表或目录
    - 支持两种抠图方式：
        rembg      — 通用 AI 模型，适合复杂背景；对浅色文字效果有限
        chroma_key — 色键抠图，适配 poc_title_gen_v2.py 的纯绿底输出，边缘精确
    - 输出文件名追加 _nobg 后缀，保存到 output_dir
    - 生成 report.md，含处理参数记录与文件列表

运行方式：
    uv run bg_remove.py
"""

import io
import logging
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

# =============================================================================
# CONFIG
# =============================================================================
CONFIG = {
    # 图片来源：填路径列表（文件或目录均可，目录会展开其中所有 PNG/JPG）
    "images": [
        # 填入 poc_title_gen_v2.py 的输出目录，例如：
        "/Users/admin/Downloads/Code/empty/output/20260424_164240/When_Love_Walked_Away",
    ],

    # 输出目录：None → 在原图所在目录下新建 nobg/ 子目录
    "output_dir": None,

    # 抠图方式：
    #   "chroma_key" — 色键抠图（配合 poc_title_gen_v2.py chroma_key_color="#00FF00" 使用）
    #   "rembg"      — AI 模型抠图（通用，但对浅色文字效果较差）
    "method": "rembg",

    # -------------------------------------------------------------------------
    # chroma_key 参数（method="chroma_key" 时生效）
    # -------------------------------------------------------------------------

    # 目标背景色 RGB tuple，需与生成时的 chroma_key_color 一致
    "chroma_key_color": (0, 255, 0),

    # threshold_low：色差低于此值的像素完全透明（背景核心区）
    # threshold_high：色差高于此值的像素完全不透明（文字核心区）
    # 两者之间线性过渡，调大 threshold_high 可减少绿色残留
    # 调小 threshold_low 可减少文字边缘被误抠
    "threshold_low": 40,
    "threshold_high": 110,

    # -------------------------------------------------------------------------
    # rembg 参数（method="rembg" 时生效）
    # -------------------------------------------------------------------------

    # 可选：u2net / u2netp / isnet-general-use / birefnet-general
    "rembg_model": "birefnet-general",
}
# =============================================================================


def resolve_image_paths(sources: list[str]) -> list[Path]:
    paths: list[Path] = []
    for src in sources:
        p = Path(src)
        if p.is_dir():
            for ext in ("*.png", "*.jpg", "*.jpeg", "*.webp"):
                paths.extend(sorted(p.glob(ext)))
        elif p.is_file():
            paths.append(p)
        else:
            log.warning("路径不存在，跳过：%s", src)
    return paths


def chroma_key_remove(
    img_path: Path,
    key_color: tuple[int, int, int],
    threshold_low: int,
    threshold_high: int,
) -> bytes:
    img = Image.open(img_path).convert("RGBA")
    arr = np.array(img, dtype=np.float32)

    diff = np.sqrt(
        (arr[..., 0] - key_color[0]) ** 2 +
        (arr[..., 1] - key_color[1]) ** 2 +
        (arr[..., 2] - key_color[2]) ** 2
    )

    span = max(threshold_high - threshold_low, 1)
    alpha = np.clip((diff - threshold_low) / span * 255, 0, 255).astype(np.uint8)

    result = arr.copy().astype(np.uint8)
    result[..., 3] = alpha

    buf = io.BytesIO()
    Image.fromarray(result, "RGBA").save(buf, format="PNG")
    return buf.getvalue()


def rembg_remove(img_path: Path, session) -> bytes:
    from rembg import remove
    return remove(img_path.read_bytes(), session=session)


def process_image(img_path: Path, out_dir: Path, cfg: dict, session) -> Path:
    if cfg["method"] == "chroma_key":
        result_bytes = chroma_key_remove(
            img_path,
            cfg["chroma_key_color"],
            cfg["threshold_low"],
            cfg["threshold_high"],
        )
    else:
        result_bytes = rembg_remove(img_path, session)

    out_path = out_dir / f"{img_path.stem}_nobg.png"
    out_path.write_bytes(result_bytes)
    return out_path


def write_report(
    pairs: list[tuple[Path, Path | None]],
    out_dir: Path,
    cfg: dict,
) -> Path:
    report_path = out_dir / "report.md"
    method = cfg["method"]
    if method == "chroma_key":
        params = (
            f"color=RGB{cfg['chroma_key_color']}  "
            f"threshold_low={cfg['threshold_low']}  "
            f"threshold_high={cfg['threshold_high']}"
        )
    else:
        params = f"model={cfg['rembg_model']}"

    lines = [
        "# 透明背景处理报告\n",
        f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n",
        f"方法：`{method}`  参数：`{params}`\n\n",
        "| 文件 | 状态 |\n",
        "|------|------|\n",
    ]
    for src, dst in pairs:
        status = f"✓ `{dst.name}`" if dst else "✗ 失败"
        lines.append(f"| `{src.name}` | {status} |\n")

    report_path.write_text("".join(lines), encoding="utf-8")
    return report_path


def main() -> None:
    image_paths = resolve_image_paths(CONFIG["images"])
    if not image_paths:
        log.error("未找到任何图片，请检查 CONFIG[\"images\"]")
        return

    image_paths = [p for p in image_paths if not p.stem.endswith("_nobg")]
    log.info("共找到 %d 张图片", len(image_paths))

    if CONFIG["output_dir"]:
        out_dir = Path(CONFIG["output_dir"])
    else:
        parent_dirs = {p.parent for p in image_paths}
        base = next(iter(parent_dirs)) if len(parent_dirs) == 1 else Path(".")
        out_dir = base / f"nobg_{CONFIG['method']}"
    out_dir.mkdir(parents=True, exist_ok=True)
    log.info("输出目录：%s", out_dir)

    method = CONFIG["method"]
    log.info("抠图方式：%s", method)

    session = None
    if method == "rembg":
        from rembg import new_session
        log.info("加载 rembg 模型：%s", CONFIG["rembg_model"])
        session = new_session(CONFIG["rembg_model"])
    elif method == "chroma_key":
        log.info(
            "色键参数：color=RGB%s  low=%s  high=%s",
            CONFIG["chroma_key_color"], CONFIG["threshold_low"], CONFIG["threshold_high"],
        )

    pairs: list[tuple[Path, Path | None]] = []
    success = 0
    fail = 0

    for img_path in image_paths:
        log.info("处理：%s", img_path.name)
        try:
            out_path = process_image(img_path, out_dir, CONFIG, session)
            pairs.append((img_path, out_path))
            success += 1
            log.info("  ✓ 已保存：%s", out_path.name)
        except Exception as exc:
            pairs.append((img_path, None))
            fail += 1
            log.error("  ✗ 失败：%s  原因：%s", img_path.name, exc)

    report = write_report(pairs, out_dir, CONFIG)
    log.info("==============================")
    log.info("完成  成功 %d  失败 %d", success, fail)
    log.info("输出目录：%s", out_dir)
    log.info("报告：%s", report)
    log.info("==============================")


if __name__ == "__main__":
    main()
