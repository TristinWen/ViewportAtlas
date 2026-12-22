"""Texture sampling for simple sprites, 9-slice borders and RawImage."""

import re
from PIL import Image


def cuts(length, a, b, scale):
    factor = min(scale, length / (a + b)) if a + b else scale
    return [0, round(a * factor), length - round(b * factor), length]


def sliced(src, size, border, scale, center):
    l, b, r, t = border
    dest = Image.new("RGBA", size)
    sx, sy = cuts(src.width, l, r, 1), cuts(src.height, t, b, 1)
    dx, dy = cuts(size[0], l, r, scale), cuts(size[1], t, b, scale)
    for x in range(3):
        for y in range(3):
            if not center and x == y == 1:
                continue
            patch = dx[x + 1] - dx[x], dy[y + 1] - dy[y]
            if min(patch) > 0:
                # A zero-width UV strip samples the shared seam in Unity.
                u, v = min(sx[x], src.width - 1), min(sy[y], src.height - 1)
                piece = src.crop((u, v, max(u + 1, sx[x + 1]), max(v + 1, sy[y + 1])))
                dest.paste(piece.resize(patch), (dx[x], dy[y]))
    return dest


def texture(png, size, data, scale, warnings, path):
    with Image.open(png) as original:
        if original.width * original.height > 32000000:
            raise ValueError("Texture exceeds pixel budget")
        src = original.convert("RGBA")
    if "m_Texture" in data:
        uv = data["m_UVRect"]
        x, y, w, h = (uv[k] for k in ("x", "y", "width", "height"))
        if 0 <= x < x + w <= 1 and 0 <= y < y + h <= 1:
            return src.resize(
                size,
                box=(
                    x * src.width,
                    (1 - y - h) * src.height,
                    (x + w) * src.width,
                    (1 - y) * src.height,
                ),
            )
        warnings.append(path + ": tiled or flipped UV ignored")
    if data.get("m_Type") == 1:
        meta = png.with_name(png.name + ".meta").read_text("utf-8-sig")
        spec = re.search(r"spriteBorder: *\{([^}]+)", meta)
        if spec:
            border = [float(n.split(":")[1]) for n in spec[1].split(",")]
            ppu = re.search(r"spritePixelsToUnits: *([0-9.]+)", meta)
            factor = (
                scale
                * 100
                / (float(ppu[1]) if ppu else 100)
                / max(0.01, data.get("m_PixelsPerUnitMultiplier", 1))
            )
            if any(border):
                return sliced(src, size, border, factor, data.get("m_FillCenter", 1))
        else:
            warnings.append(path + ": missing slice metadata")
    if data.get("m_PreserveAspect"):
        ratio = min(size[0] / src.width, size[1] / src.height)
        dims = tuple(max(1, round(n * ratio)) for n in src.size)
        dest = Image.new("RGBA", size)
        dest.paste(src.resize(dims), tuple((a - b) // 2 for a, b in zip(size, dims)))
        return dest
    return src.resize(size, Image.Resampling.BILINEAR)
