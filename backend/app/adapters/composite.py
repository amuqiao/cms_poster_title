"""Composite transparent title PNG onto poster."""
import io

from PIL import Image


def composite_title(
    poster_data: bytes,
    title_data: bytes,
    width_ratio: float = 0.88,
    bottom_offset_ratio: float = 0.10,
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
