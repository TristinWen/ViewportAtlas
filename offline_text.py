"""Approximate static TMP and legacy Text using installed or user-supplied fonts."""

import math
import re
from functools import lru_cache

from PIL import Image, ImageColor, ImageDraw, ImageFont


@lru_cache(maxsize=32)
def font_for(size, bold, custom):
    names = (
        [custom]
        if custom
        else [
            "msyhbd.ttc" if bold else "msyh.ttc",
            "PingFang.ttc",
            "NotoSansCJK-Regular.ttc",
            "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
        ]
    )
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    if custom:
        raise ValueError("Cannot open --font")
    return ImageFont.load_default(size=size)


def measure_lines(data, w, scale, custom, warnings, path):
    legacy = data.get("m_FontData", {})
    px = round(data.get("m_fontSize", legacy.get("m_FontSize", 14)) * scale)
    if not 0 < px <= 2048:
        raise ValueError("Font size outside supported range")
    bold = bool(data.get("m_fontStyle", legacy.get("m_FontStyle", 0)) & 1)
    font = font_for(px, bold, custom)
    fallback = "Approximate text using " + str(getattr(font, "path", "Pillow default"))
    if fallback not in warnings:
        warnings.append(fallback)
    value = data.get("m_text", data.get("m_Text", ""))
    value = "" if value is None else str(value)
    value = value.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    color = data.get("m_fontColor", data.get("m_Color", {}))
    base = tuple(round(color.get(c, 1) * 255) for c in "rgba")
    rgba = base
    wrap = data.get("m_enableWordWrapping", legacy.get("m_HorizontalOverflow", 0) == 0)
    lines = [[]]
    lengths = [0.0]
    widths = {}
    if len(value) > 32000:
        raise ValueError("Text too long")
    for part in re.split(r"(<[^>\n]{1,80}>)", value):
        if part.startswith("<") and part.endswith(">"):
            if re.fullmatch(r"<color=#[\da-fA-F]{6}>", part):
                rgba = ImageColor.getrgb(part[7:-1]) + (base[3],)
            elif part == "</color>":
                rgba = base
            elif part.lower() == "<br>":
                part = "\n"
            else:
                warnings.append(path + ": ignored rich text tag")
            if part != "\n":
                continue
        for c in part:
            if c not in widths:
                widths[c] = font.getlength(c) if c != "\n" else 0
            advance = widths[c]
            if c == "\n" or (wrap and lines[-1] and lengths[-1] + advance > w):
                lines.append([])
                lengths.append(0.0)
            if c != "\n":
                lines[-1].append((c, rgba, advance))
                lengths[-1] += advance
    return font, px, lines, lengths


def fit_text(data, box, pivot, fitter, scale, custom, warnings, path):
    x, y, w, h = box
    horizontal = fitter.get("m_HorizontalFit") == 2
    vertical = fitter.get("m_VerticalFit") == 2
    if horizontal or vertical:
        _, px, lines, lengths = measure_lines(
            data, math.inf if horizontal else w, scale, custom, warnings, path
        )
        if horizontal:
            width = math.ceil(max(lengths))
            x += (w - width) * pivot["x"]
            w = width
        if vertical:
            height = px + (len(lines) - 1) * round(px * 1.2)
            y += (h - height) * pivot["y"]
            h = height
    return x, y, w, h


def paint_text(data, size, scale, custom, warnings, path):
    w, h = size
    legacy = data.get("m_FontData", {})
    font, px, lines, lengths = measure_lines(data, w, scale, custom, warnings, path)
    image = Image.new("RGBA", size)
    draw = ImageDraw.Draw(image)
    anchor = legacy.get("m_Alignment", 0)
    ax = {1: 0, 2: 0.5, 4: 1}.get(data.get("m_HorizontalAlignment"), (anchor % 3) / 2)
    ay = {256: 0, 512: 0.5, 1024: 1}.get(
        data.get("m_VerticalAlignment"), (anchor // 3) / 2
    )
    step = round(px * 1.2)
    total = px + (len(lines) - 1) * step
    if max(lengths) > w or total > h:
        warnings.append(path + ": approximate text exceeds rect")
    y = (h - total) * ay + px / 2
    for line, length in zip(lines, lengths):
        x = (w - length) * ax
        for c, fill, advance in line:
            draw.text((x, y), c, font=font, fill=fill, anchor="lm")
            x += advance
        y += step
    return image
