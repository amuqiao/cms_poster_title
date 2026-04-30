"""Background removal via AutoChromaKey + SpillSuppress pipeline."""
import io

import numpy as np
from PIL import Image


def sample_bg_color(data: bytes, corner_n: int = 10) -> tuple[tuple[int, int, int], int]:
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


def spill_suppress(data: bytes, green_ratio: float = 1.05) -> bytes:
    img = Image.open(io.BytesIO(data)).convert("RGBA")
    arr = np.array(img, dtype=np.float32)
    edge_mask = (arr[..., 3] > 0) & (arr[..., 3] < 255)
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


def remove_background(data: bytes, transition_span: int = 25, green_ratio: float = 1.05) -> bytes:
    key_color, auto_low = sample_bg_color(data)
    data = chroma_key_remove(data, key_color, auto_low, auto_low + transition_span)
    data = spill_suppress(data, green_ratio=green_ratio)
    return data
