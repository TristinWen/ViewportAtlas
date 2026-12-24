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
    exact = data.get("m_fontSize", legacy.get("m_FontSize", 14)) * scale
    px = round(exact)
    if not 0 < px <= 2048:
        raise ValueError("Font size outside supported range")
    bold = bool(data.get("m_fontStyle", legacy.get("m_FontStyle", 0)) & 1)
    source = data.get("_preview_style", {}).get("font")
    try:
        font = font_for(px, bold, custom or source)
    except ValueError:
        if custom:
            raise
        warnings.append(path + ": project font unavailable")
        font = font_for(px, bold, None)
    fallback = "Approximate text using " + str(getattr(font, "path", "Pillow default"))
    if fallback not in warnings:
        warnings.append(fallback)
    value = data.get("m_text", data.get("m_Text", ""))
    value = "" if value is None else str(value)
    value = value.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    color = data.get("m_fontColor", data.get("m_Color", {}))
    base = tuple(round(color.get(c, 1) * 255) for c in "rgba")
    rgba = base
    palette = []
    wrap = data.get("m_enableWordWrapping", legacy.get("m_HorizontalOverflow", 0) == 0)
    lines = [[]]
    lengths = [0.0]
    word_start = 0
    widths = {}
    atlas = data.get("_preview_style", {}).get("atlas")
    units = data.get("_preview_style", {}).get("units", 0)
    metrics = font
    if (
        not custom
        and source
        and 16 <= units <= 4096
        and getattr(font, "path", None) == source
    ):
        metrics = font_for(units, bold, source)
    # Preserve fractional design advances while rasterizing at integral sizes.
    if not legacy and (metrics is not font or atlas):
        px = exact
    if len(value) > 32000:
        raise ValueError("Text too long")
    rich = data.get("m_isRichText", legacy.get("m_RichText", True))
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    if data.get("m_parseCtrlCharacters"):
        value = value.replace(r"\n", "\n").replace(r"\t", "\t")
    parts = re.split(r"(<[^>\n]{1,80}>)", value) if rich else [value]
    literal = False
    for part in parts:
        tag = part.lower()
        if rich and tag in ("<noparse>", "</noparse>"):
            literal = tag == "<noparse>"
            continue
        if rich and not literal and part.startswith("<") and part.endswith(">"):
            color_tag = re.fullmatch(
                r"<(?:color=)?(#(?:[a-f0-9]{3,4}|[a-f0-9]{6}|[a-f0-9]{8}))>", tag
            )
            if color_tag:
                palette.append(rgba)
                r, g, b, a = ImageColor.getcolor(color_tag[1], "RGBA")
                rgba = (r, g, b, min(a, base[3]))
            elif tag == "</color>":
                rgba = palette.pop() if palette else base
            elif tag in ("<br>", "<br/>", "<br />"):
                part = "\n"
            elif re.fullmatch(r"<alpha=#[a-f0-9]{2}>", tag):
                rgba = (*rgba[:3], min(base[3], int(tag[-3:-1], 16)))
            else:
                warnings.append(path + ": ignored rich text tag")
            if part != "\n":
                continue
        for c in part:
            if c not in widths:
                advance = atlas.advance(c, px) if atlas else None
                widths[c] = (
                    advance
                    if advance is not None
                    else (metrics.getlength(c) * px / metrics.size if c != "\n" else 0)
                )
            advance = (
                widths[c]
                + (
                    data.get("m_characterSpacing", 0)
                    + (data.get("m_wordSpacing", 0) if c.isspace() else 0)
                )
                * px
                / 100
            )
            if c == "\n":
                lines.append([])
                lengths.append(0.0)
            elif wrap and lines[-1] and lengths[-1] + advance > w and not c.isspace():
                # Carry an unfinished Latin word (including rich text colors)
                # across the break. Fall back to glyph breaks for long tokens.
                line = lines[-1]
                cut = word_start if c.isascii() and c.isalnum() else len(line)
                tail = line[cut:] if cut else []
                carried = sum(item[2] for item in tail)
                if carried + advance > w:
                    tail, carried = [], 0
                if tail:
                    del line[cut:]
                while line and line[-1][0] in (" ", "\t"):
                    line.pop()
                lengths[-1] = sum(item[2] for item in line)
                lines.append(tail)
                lengths.append(carried)
                word_start = 0
            if not (c.isascii() and c.isalnum()):
                word_start = 0 if c == "\n" else len(lines[-1]) + 1
            if c != "\n":
                lines[-1].append((c, rgba, advance))
                lengths[-1] += advance
    # A terminal TMP line feed finishes the current line without another line box.
    if not legacy and len(lines) > 1 and not lines[-1]:
        lines.pop()
        lengths.pop()
    return font, px, lines, lengths


def line_step(data, px):
    face = data.get("_preview_style", {}).get("line_height", 1.2)
    spacing = data.get("m_FontData", {}).get("m_LineSpacing", 1)
    stride = px * (face * spacing + data.get("m_lineSpacing", 0) / 100)
    return max(1, round(stride) if "m_FontData" in data else stride)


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
            height = px + (len(lines) - 1) * line_step(data, px)
            y += (h - height) * pivot["y"]
            h = height
    return x, y, w, h


def alignment(data):
    anchor = data.get("m_FontData", {}).get("m_Alignment", 0)
    packed = data.get("m_textAlignment", 0)
    horizontal = data.get("m_HorizontalAlignment") or (packed & 255)
    vertical = data.get("m_VerticalAlignment") or (packed & 65280)
    return (
        {1: 0, 2: 0.5, 4: 1}.get(horizontal, (anchor % 3) / 2),
        {256: 0, 512: 0.5, 1024: 1}.get(vertical, (anchor // 3) / 2),
    )


def layout_text(
    data, w, h, scale, custom, warnings, path, diagnostics=None, layout_height=None
):
    legacy = data.get("m_FontData", {})

    auto = data.get("m_enableAutoSizing", legacy.get("m_BestFit", 0))
    if auto:
        low = max(
            1, round(scale * data.get("m_fontSizeMin", legacy.get("m_MinSize", 1)))
        )
        high = min(
            2048, round(scale * data.get("m_fontSizeMax", legacy.get("m_MaxSize", 72)))
        )
        best = low
        while low <= high:
            mid = (low + high) // 2
            _, _, lines, lengths = measure_lines(
                dict(data, m_fontSize=mid / scale), w, scale, custom, [], path
            )
            if max(lengths) <= w and mid + line_step(data, mid) * (len(lines) - 1) <= h:
                best = mid
                low = mid + 1
            else:
                high = mid - 1
        data = dict(data, m_fontSize=best / scale)
    font, px, lines, lengths = measure_lines(data, w, scale, custom, warnings, path)
    stride = line_step(data, px)
    over_x = max(lengths) - w
    exact_height = layout_height is not None and not legacy
    over_y = px + (len(lines) - 1) * stride - (layout_height if exact_height else h)
    vertical_overflow = over_y > (0.001 if exact_height else (0 if legacy else 1))
    # Rounded RectTransform edges carry up to one pixel of uncertainty.
    overflow = vertical_overflow or over_x > (0 if legacy else 1)
    if diagnostics is not None and not legacy:
        diagnostics["tmp"] = dict(
            lines=len(lines),
            fontPixels=round(px, 3),
            overflow=overflow,
            # TMP Overflow can render beyond the right edge without setting
            # firstOverflowCharacterIndex. Keep that geometric risk separate.
            overflowFlag=vertical_overflow
            or (over_x > 1 and data.get("m_overflowMode", 0) in (1, 3)),
            widthRisk=over_x > 1,
            excess=[round(over_x, 3), round(over_y, 3)],
        )
    if overflow:
        warnings.append(path + ": approximate text exceeds rect")
        mode = data.get("m_overflowMode", 0)
        if mode in (1, 3):
            count = max(1, 1 + int((h - px) // stride))
            count = min(
                count, next((i + 1 for i, n in enumerate(lengths) if n > w), len(lines))
            )
            lines, lengths = lines[:count], lengths[:count]
            last = lines[-1]
            extra = font.getlength("…") if mode == 1 else 0
            fill = last[-1][1] if last else (255, 255, 255, 255)
            while last and lengths[-1] + extra > w:
                lengths[-1] -= last.pop()[2]
            if mode == 1 and extra <= w:
                last.append(("…", fill, extra))
                lengths[-1] += extra
    return font, px, lines, lengths, stride


def paint_text(
    data,
    size,
    scale,
    custom,
    warnings,
    path,
    *,
    positioned=False,
    diagnostics=None,
    layout_height=None,
):
    margin = data.get("m_margin", {})
    l, t, r, b = (round(scale * margin.get(k, 0)) for k in "xyzw")
    w, h = size[0] - l - r, size[1] - t - b
    if min(w, h) <= 0:
        image = Image.new("RGBA", size)
        return (image, 0, 0) if positioned else image
    font, px, lines, lengths, step = layout_text(
        data,
        w,
        h,
        scale,
        custom,
        warnings,
        path,
        diagnostics,
        None
        if layout_height is None
        else layout_height - scale * (margin.get("y", 0) + margin.get("w", 0)),
    )
    legacy = data.get("m_FontData", {})
    if (
        legacy
        and not legacy.get("m_VerticalOverflow", 0)
        and hasattr(font, "getmetrics")
    ):
        line_height = sum(font.getmetrics())
        visible = max(0, 1 + (h - line_height) // step)
        if visible < len(lines):
            warnings.append(path + ": legacy vertical overflow truncated text")
            lines, lengths = lines[:visible], lengths[:visible]
    # TMP Overflow expands glyph geometry without resizing the layout rect.
    dx = dy = 0
    if positioned and not legacy and data.get("m_overflowMode", 0) == 0:
        dx = math.ceil(max(0, max(lengths, default=0) - w))
        dy = math.ceil(max(0, px + step * (len(lines) - 1) - h))
        size = size[0] + 2 * dx, size[1] + 2 * dy
        if size[0] * size[1] > 32000000:
            raise ValueError("Text overflow exceeds pixel budget")
        l += dx
        t += dy
    image = Image.new("RGBA", size)
    draw = ImageDraw.Draw(image)
    ax, ay = alignment(data)
    total = px + (len(lines) - 1) * step
    y = t + (h - total) * ay + px / 2
    style = data.get("_preview_style", {})
    baseline = style.get("baseline")
    anchor_mode = "lm" if baseline is None else "ls"
    if baseline is not None:
        y += px * baseline
    weight = round(px * style.get("bold", 0)) if data.get("m_fontStyle", 0) & 1 else 0
    shadow = style.get("shadow")
    for line, length in zip(lines, lengths):
        x = l + (w - length) * ax
        for c, fill, advance in line:
            if (
                style.get("atlas")
                and not shadow
                and not weight
                and style["atlas"].paint(image, c, x, y, px, fill)
            ):
                x += advance
                continue
            if shadow:
                color, width, sx, sy = shadow
                draw.text(
                    (x + sx * px, y + sy * px),
                    c,
                    font=font,
                    fill=color,
                    stroke_width=round(width * px),
                    anchor=anchor_mode,
                )
            draw.text(
                (x, y), c, font=font, fill=fill, anchor=anchor_mode, stroke_width=weight
            )
            x += advance
        y += step
    if "face" in style:
        from PIL import ImageChops

        image = ImageChops.multiply(image, Image.new("RGBA", size, style["face"]))
    return (image, -dx, -dy) if positioned else image


def resolve_style(index, guid, material):
    """Use TMP source font and face metrics without loading the serialized atlas."""
    asset = index.get(guid)
    if not asset or asset.suffix.lower() != ".asset":
        return {}
    with asset.open("rb") as stream:
        text = stream.read(512 * 1024).decode("utf8", "ignore")
    match = re.search(r"(?m)^\s*m_SourceFontFileGUID:\s*([a-f0-9]{32})", text)
    if not match:
        return {}
    font = index.get(match[1])
    if not font or font.suffix.lower() not in (".ttf", ".otf"):
        return {}

    def number(field, default):
        m = re.search(r"(?m)^\s*(?:- )?" + field + r":\s*(-?\d+(?:\.\d+)?)", text)
        return float(m[1]) if m else default

    point = number("m_PointSize", 0)
    style = {"font": str(font)}
    if point > 0:
        style["units"] = int(number("m_UnitsPerEM", 0))
        style["line_height"] = number("m_LineHeight", point * 1.2) / point
        style["baseline"] = (
            number("m_AscentLine", point * 0.8) + number("m_DescentLine", -point * 0.2)
        ) / (2 * point)
        style["bold"] = (
            number("_WeightBold", 0)
            * number("_GradientScale", 1)
            * number("_ScaleRatioA", 1)
            / (4 * point)
        )
        mat = index.get(material) if material else None
        if mat and (mat.suffix == ".mat" or mat == asset):
            with mat.open("rb") as stream:
                text = stream.read(128 * 1024).decode("utf8", "ignore")
            face = re.search(r"_FaceColor: \{([^}]+)\}", text)
            if face:
                style["face"] = tuple(
                    max(0, min(255, round(float(v.split(":")[1]) * 255)))
                    for v in face[1].split(",")
                )
            m = re.search(r"_UnderlayColor: \{([^}]+)\}", text)
            if (
                m
                and "UNDERLAY_ON" in text.partition("m_InvalidKeywords")[0]
                and number("_UnderlayDilate", 0) > 0
            ):
                color = tuple(
                    round(float(v.split(":")[1]) * 255) for v in m[1].split(",")
                )
                factor = number("_GradientScale", 1) * number("_ScaleRatioC", 1) / point
                style["shadow"] = (
                    color,
                    number("_UnderlayDilate", 0) * factor,
                    number("_UnderlayOffsetX", 0) * factor,
                    -number("_UnderlayOffsetY", 0) * factor,
                )
    return style
