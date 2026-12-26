"""Approximate static TMP and legacy Text using installed or user-supplied fonts."""

import math
import struct
import re
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageColor, ImageDraw, ImageFont

from atlas_quality import warning
from offline_glyphs import (
    Glyph,
    break_strength,
    clusters,
    font_evidence,
    shaped_line,
    shape_policy,
    has_complex,
    supports,
)


@lru_cache(maxsize=32)
def font_for(size, bold, custom):
    if custom == "pillow:default":
        return ImageFont.load_default(size=size)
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
            if isinstance(name, tuple):
                return ImageFont.truetype(name[0], size, index=name[1])
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    if custom:
        raise ValueError("Cannot open --font")
    return ImageFont.load_default(size=size)


def select_glyph(c, size, is_bold, font, metrics, style, forced):
    if not forced:
        for candidate in (style, *style.get("fallbacks", ())):
            atlas = candidate.get("atlas")
            width = atlas.advance(c, size) if atlas else None
            if width is not None:
                return Glyph(
                    c,
                    font=font,
                    atlas=atlas,
                    source=candidate.get("atlas_path"),
                    origin="static-atlas",
                    size=size,
                ), width
            source = candidate.get("font")
            if not source:
                continue
            face_index = candidate.get("faceIndex", 0)
            try:
                face = (
                    font
                    if not face_index and source == getattr(font, "path", None)
                    else font_for(
                        round(size),
                        is_bold,
                        (source, face_index) if face_index else source,
                    )
                )
            except ValueError:
                continue
            if supports(face, c):
                design = metrics if face is font else face
                return Glyph(
                    c,
                    font=face,
                    source=source,
                    size=size,
                    face_index=face_index,
                    origin=candidate.get("origin", "project-source"),
                ), design.getlength(c) * size / design.size
    # The project chain is exhausted. Always expose replacement, even if
    # the host font has a visible glyph for a character the project lacks.
    face = (
        font
        if forced or not style.get("font")
        else font_for(round(size), is_bold, None)
    )
    missing = not supports(face, c)
    replacement = "�" if missing else c
    return Glyph(
        c,
        font=face,
        source=getattr(face, "path", None),
        origin="explicit" if forced else "system-fallback",
        size=size,
        missing=missing,
        display=replacement,
    ), face.getlength(replacement) * size / face.size


class TextLine(list):
    """Track source coordinates even when a wrap trims a space or hard break."""

    def __init__(self, items=(), first_cluster=0, first_character=0, trailing=0):
        super().__init__(items)
        self.first_cluster = first_cluster
        self.first_character = first_character
        self.trailing = trailing

    def copy(self):
        return TextLine(self, self.first_cluster, self.first_character, self.trailing)

    def following(self, items=()):
        return TextLine(
            items,
            self.first_cluster + len(self) + self.trailing,
            self.first_character + sum(len(c) for c, *_ in self) + self.trailing,
        )


def wrap_before(lines, lengths, c, advance, w, rules):
    line = lines[-1]
    right = c
    emergency = None
    carried = 0
    cut = None
    for i in range(len(line), 0, -1):
        strength = break_strength(line[i - 1][0], right, rules)
        if strength == 2:
            cut = i
            break
        if strength == 1 and emergency is None:
            emergency = i
        right = line[i - 1][0]
        carried += line[i - 1][2]
        if carried + advance > w and emergency is not None:
            break
    cut = cut or emergency
    if cut is None:
        return
    tail = line[cut:]
    del line[cut:]
    while line and line[-1][0] in (" ", "\t", "\u200b"):
        line.pop()
        line.trailing += 1
    lengths[-1] = sum(item[2] for item in line)
    lines.append(line.following(tail))
    lengths.append(sum(item[2] for item in tail))


def wrap_shaped(paragraph, w, face, options, rules):
    """Measure complete prefixes before choosing breaks, preserving shaping context."""
    offset = 0
    row = TextLine(
        first_cluster=paragraph.first_cluster, first_character=paragraph.first_character
    )
    while offset < len(paragraph):
        remaining = len(paragraph) - offset

        def fits(n):
            return (
                face.getlength(
                    "".join(c for c, *_ in paragraph[offset : offset + n]), **options
                )
                <= w
            )

        lo, hi = 1, min(remaining, 8)
        while hi < remaining and fits(hi):
            lo, hi = hi, min(remaining, hi * 2)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if fits(mid):
                lo = mid
            else:
                hi = mid - 1
        cut = offset + lo
        if cut < len(paragraph):
            for candidate in range(cut, offset, -1):
                left = paragraph[candidate - 1][0]
                right = paragraph[candidate][0]
                if left[-1] in " \t-/\u200b" and break_strength(left, right, rules):
                    cut = candidate
                    break
            while cut < len(paragraph) and (
                paragraph[cut][0] == " "
                or not break_strength(paragraph[cut - 1][0], paragraph[cut][0], rules)
            ):
                cut += 1
        row.extend(paragraph[offset:cut])
        while len(row) > 1 and row[-1][0] in (" ", "\t", "\u200b"):
            row.pop()
            row.trailing += 1
        if cut == len(paragraph):
            row.trailing += paragraph.trailing
        yield row
        row = row.following()
        offset = cut


def measure_lines(data, w, scale, custom, warnings, path):
    style = data.get("_preview_style", {})
    cache = style.get("_measure_cache")
    if cache is None or custom:
        return _measure(data, w, scale, custom, warnings, path)
    # Ignore host names and instance IDs. Include every field that changes
    # parsing, measurement or run colors. Never persist the key or label.
    fields = (
        "m_text",
        "m_Text",
        "m_FontData",
        "m_fontSize",
        "m_fontStyle",
        "m_fontColor",
        "m_Color",
        "m_enableWordWrapping",
        "m_isRichText",
        "m_parseCtrlCharacters",
        "m_wordSpacing",
        "m_characterSpacing",
        "m_enableKerning",
        "m_isRightToLeft",
        "m_isRightToLeftText",
    )
    values = repr(tuple(data.get(field) for field in fields))
    if len(values) > 8192:
        return _measure(data, w, scale, custom, warnings, path)
    key = (style["_style_key"], w, scale, values)
    hit = cache.get(key)
    if (
        hit is not None
        and style.get("spriteLookup")
        and "<sprite" in str(data.get("m_text", "")).lower()
    ):
        style["spriteLookup"](None)  # replay table dependencies for this host
    if hit is None:
        notes = []
        output = _measure(data, w, scale, custom, notes, "")
        hit = output, notes
        _, _, lines, _ = output
        cost = sum(max(1, len(line)) for line in lines)
        if len(notes) <= 32:
            cache.put(key, hit, cost)
    (font, px, lines, lengths), notes = hit
    for note in notes:
        if note.startswith(":"):
            warnings.append(warning(path + note, note.details["code"], path, "Text"))
        elif note not in warnings:
            warnings.append(warning(note, note.details["code"], path, "Text"))
    # Truncation and ellipsis may modify lists during layout.
    return font, px, [line.copy() for line in lines], list(lengths)


def _measure(data, w, scale, custom, warnings, path):
    legacy = data.get("m_FontData", {})
    exact = data.get("m_fontSize", legacy.get("m_FontSize", 14)) * scale
    px = round(exact)
    if not 0 < px <= 2048:
        raise ValueError("Font size outside supported range")
    bold = bool(data.get("m_fontStyle", legacy.get("m_FontStyle", 0)) & 1)
    style = data.get("_preview_style", {})
    source = style.get("font")
    try:
        font = font_for(px, bold, custom or source)
    except ValueError:
        if custom:
            raise
        warnings.append(
            warning(path + ": project font unavailable", "font-fallback", path, "Text")
        )
        font = font_for(px, bold, None)
    font_name = getattr(font, "path", None)
    fallback = "Approximate text using " + (
        Path(font_name).name if isinstance(font_name, (Path, str)) else "Pillow default"
    )
    if fallback not in warnings:
        warnings.append(warning(fallback, "font-fallback", path, "Text"))
    value = data.get("m_text", data.get("m_Text", ""))
    value = "" if value is None else str(value)
    value = value.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    color = data.get("m_fontColor", data.get("m_Color", {}))
    base = tuple(round(color.get(c, 1) * 255) for c in "rgba")
    rgba = base
    palette = []
    wrap = data.get("m_enableWordWrapping", legacy.get("m_HorizontalOverflow", 0) == 0)
    policy = shape_policy(data)
    defer_wrap = (
        wrap
        and math.isfinite(w)
        and len(value) <= 4096
        and policy.get("enabled", True)
        and getattr(font, "layout_engine", None) == ImageFont.Layout.RAQM
        and has_complex(value, policy)
    )
    lines = [TextLine()]
    lengths = [0.0]
    missing = False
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
    span = (px, bold, 0.0, 0.0)
    stack = []
    offset = 0
    for part in parts:
        part_start = offset
        offset += len(part)
        inline = None
        tag = part.lower()
        if rich and tag in ("<noparse>", "</noparse>"):
            literal = tag == "<noparse>"
            continue
        if rich and not literal and part.startswith("<") and part.endswith(">"):
            color_tag = re.fullmatch(
                r"<(?:color=)?(#(?:[a-f0-9]{3,4}|[a-f0-9]{6}|[a-f0-9]{8}))>", tag
            )
            size_tag = re.fullmatch(r"<size=([+-]?\d+(?:\.\d+)?)(%|em|px)?>", tag)
            spacing_tag = re.fullmatch(r"<cspace=([+-]?\d+(?:\.\d+)?)(em|px)?>", tag)
            sprite_tag = re.fullmatch(
                r"""<sprite(?:\s+(?:name|index))?=["']?([^>"']+)["']?>""", part, re.I
            )
            size, heavy, shift, spacing = span
            if color_tag:
                palette.append(rgba)
                r, g, b, a = ImageColor.getcolor(color_tag[1], "RGBA")
                rgba = (r, g, b, min(a, base[3]))
            elif tag == "</color>":
                rgba = palette.pop() if palette else base
            elif re.fullmatch(r"<font-weight=[1-9]00>", tag):
                stack.append(("font-weight", span))
                span = (size, int(tag[-4:-1]) >= 600, shift, spacing)
            elif size_tag:
                stack.append(("size", span))
                raw, unit = size_tag.groups()
                number = float(raw) * (
                    px / 100 if unit == "%" else px if unit == "em" else scale
                )
                span = (
                    max(1, min(2048, number + (size if raw[0] in "+-" else 0))),
                    heavy,
                    shift,
                    spacing,
                )
            elif spacing_tag:
                stack.append(("cspace", span))
                span = (
                    size,
                    heavy,
                    shift,
                    float(spacing_tag[1]) * (size if spacing_tag[2] == "em" else scale),
                )
            elif tag in ("<b>", "<sup>", "<sub>"):
                stack.append((tag[1:-1], span))
                if tag == "<b>":
                    span = (size, True, shift, spacing)
                else:
                    span = (
                        max(1, size * 0.6),
                        heavy,
                        shift + size * (-0.35 if tag == "<sup>" else 0.2),
                        spacing,
                    )
            elif tag.startswith("</") and stack and tag[2:-1] == stack[-1][0]:
                _, span = stack.pop()
            elif sprite_tag:
                inline = style.get("inline", {}).get(sprite_tag[1])
                if not inline and style.get("spriteLookup"):
                    inline = style["spriteLookup"](sprite_tag[1])
                if not inline:
                    warnings.append(
                        warning(
                            f"{path}: unresolved inline sprite at {part_start}",
                            "texture-unresolved",
                            path,
                            "Text",
                        )
                    )
                part = "\ufffc"
            elif tag in ("<br>", "<br/>", "<br />"):
                part = "\n"
            elif re.fullmatch(r"<alpha=#[a-f0-9]{2}>", tag):
                rgba = (*rgba[:3], min(base[3], int(tag[-3:-1], 16)))
            else:
                warnings.append(
                    warning(
                        f"{path}: ignored rich text tag at {part_start}",
                        "unsupported",
                        path,
                        "Text",
                    )
                )
            if part not in ("\n", "\ufffc"):
                continue
        for c in clusters(part):
            if c == "\n":
                lines[-1].trailing = 1
                lines.append(lines[-1].following())
                lengths.append(0.0)
                continue
            size, heavy, shift, spacing = span
            key = c, span, inline
            if key not in widths:
                if inline:
                    spec = (
                        inline
                        if isinstance(inline, tuple)
                        else (inline, None, 1, 1, 1, 0, 0.8)
                    )
                    glyph = Glyph(c, size=size, source=spec[0], sprite=spec)
                    advance = size * spec[2]
                else:
                    run_font = font
                    if round(size) != font.size or heavy != bold:
                        run_font = font_for(
                            round(size),
                            heavy,
                            custom
                            or (
                                source
                                if getattr(font, "path", None) == source
                                else None
                            ),
                        )
                    design = run_font if metrics is font else metrics
                    glyph, advance = select_glyph(
                        c, size, heavy, run_font, design, style, custom
                    )
                glyph.shift = shift
                glyph.heavy = heavy and not bold
                widths[key] = glyph, advance + spacing
            glyph, advance = widths[key]
            missing |= getattr(glyph, "missing", False)
            advance = (
                advance
                + (
                    data.get("m_characterSpacing", 0)
                    + (data.get("m_wordSpacing", 0) if c.isspace() else 0)
                )
                * size
                / 100
            )
            if c in ("\u200b", "\u2060", "\ufeff"):
                advance = 0
            adjustment = 0
            if lines[-1] and data.get("m_enableKerning", False):
                previous, prior_color, prior_advance = lines[-1][-1]
                page = getattr(glyph, "atlas", None)
                if page is not None and page is getattr(previous, "atlas", None):
                    adjustment = page.kerning(previous, glyph, size)
                elif (
                    not page
                    and c.isascii()
                    and previous.isascii()
                    and not inline
                    and glyph.font is getattr(previous, "font", None)
                    and previous.size == size
                ):
                    face = glyph.font
                    adjustment = (
                        (
                            face.getlength(previous + c)
                            - face.getlength(previous)
                            - face.getlength(c)
                        )
                        * size
                        / face.size
                    )
            if (
                wrap
                and not defer_wrap
                and lines[-1]
                and lengths[-1] + advance + adjustment > w
                and not c.isspace()
            ):
                wrap_before(lines, lengths, c, advance, w, style.get("breaks", {}))
            if adjustment and lines[-1]:
                lines[-1][-1] = (previous, prior_color, prior_advance + adjustment)
                lengths[-1] += adjustment
            lines[-1].append((glyph, rgba, advance))
            lengths[-1] += advance
    if missing:
        warnings.append(
            warning(
                path + ": missing glyphs, using replacement",
                "missing-glyph",
                path,
                "Text",
            )
        )
    # A terminal TMP line feed finishes the current line without another line box.
    if not legacy and len(lines) > 1 and not lines[-1]:
        lines.pop()
        lengths.pop()
    if defer_wrap:
        paragraphs = lines
        lines = []
        lengths = []
        for paragraph in paragraphs:
            shaped = shaped_line(paragraph, warnings, path, policy)
            if shaped:
                for row in wrap_shaped(
                    paragraph, w, shaped[1], shaped[3], style.get("breaks", {})
                ):
                    lines.append(row)
                    lengths.append(sum(x[2] for x in row))
            else:
                lines.append(
                    TextLine(
                        first_cluster=paragraph.first_cluster,
                        first_character=paragraph.first_character,
                    )
                )
                lengths.append(0.0)
                for c, color, advance in paragraph:
                    if lines[-1] and lengths[-1] + advance > w and not c.isspace():
                        wrap_before(
                            lines, lengths, c, advance, w, style.get("breaks", {})
                        )
                    lines[-1].append((c, color, advance))
                    lengths[-1] += advance
                lines[-1].trailing = paragraph.trailing
    for i, line in enumerate(lines):
        shaped = shaped_line(line, warnings, path, policy)
        if shaped and lengths[i] > 0:
            text, face, _, options = shaped
            width = face.getlength(text, **options)
            lines[i][:] = [
                (g, fill, advance * width / lengths[i]) for g, fill, advance in line
            ]
            lengths[i] = width
    return font, px, lines, lengths


def line_step(data, px):
    face = data.get("_preview_style", {}).get("line_height", 1.2)
    spacing = data.get("m_FontData", {}).get("m_LineSpacing", 1)
    stride = px * (face * spacing + data.get("m_lineSpacing", 0) / 100)
    return max(1, round(stride) if "m_FontData" in data else stride)


def line_boxes(data, px, lines):
    """Vertical metrics in local pixels. Each tuple is top, ascent and descent."""
    style = data.get("_preview_style", {})
    fraction = max(0, min(1, 0.5 + style.get("baseline", 0.3)))
    stride = line_step(data, px)
    top = 0.0
    rows = []
    rich = "<" in str(data.get("m_text", data.get("m_Text", "")))
    for line in lines:
        if rich and line:
            above = below = largest = 0
            for glyph, _, _ in line:
                size = getattr(glyph, "size", px)
                shift = getattr(glyph, "shift", 0)
                above = max(above, size * fraction - shift)
                below = max(below, size * (1 - fraction) + shift)
                largest = max(largest, size)
            lead = line_step(data, largest) - largest
        else:
            above = px * fraction
            below = px - above
            lead = stride - px
        rows.append((top, above, below))
        top += max(1, above + below + lead)
    return rows


def block_height(data, px, lines):
    if not lines or ("m_text" in data and data.get("m_text") in ("", None)):
        return 0
    if "<" not in str(data.get("m_text", data.get("m_Text", ""))):
        return px + (len(lines) - 1) * line_step(data, px)
    return sum(line_boxes(data, px, lines)[-1])


def fit_text(data, box, pivot, fitter, scale, custom, warnings, path):
    x, y, w, h = box
    horizontal = fitter.get("m_HorizontalFit") == 2
    vertical = fitter.get("m_VerticalFit") == 2
    if horizontal or vertical:
        margin = data.get("m_margin", {})
        mx, my = (
            scale * (margin.get(i, 0) + margin.get(j, 0)) for i, j in ("xz", "yw")
        )
        _, px, lines, lengths = measure_lines(
            data,
            math.inf if horizontal else max(1, w - mx),
            scale,
            custom,
            warnings,
            path,
        )
        if horizontal:
            width = math.ceil(max(lengths) + mx)
            x += (w - width) * pivot["x"]
            w = width
        if vertical:
            height = my + block_height(data, px, lines)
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


def mono_width_stalls(limit):
    """A Mono float field can round below the extended-precision quotient."""

    def single(value):
        return struct.unpack("f", struct.pack("f", value))[0]

    quotient = single(limit) / 100
    return single(quotient) < quotient


def layout_text(
    data,
    w,
    h,
    scale,
    custom,
    warnings,
    path,
    diagnostics=None,
    layout_height=None,
    layout_width=None,
):
    legacy = data.get("m_FontData", {})

    requested = data.get("m_fontSize", legacy.get("m_FontSize", 14))
    auto = data.get("m_enableAutoSizing", legacy.get("m_BestFit", 0))
    ratio = 1.0
    reason = "fixed"
    if auto:
        low = max(
            1, round(scale * data.get("m_fontSizeMin", legacy.get("m_MinSize", 1)))
        )
        high = min(
            2048, round(scale * data.get("m_fontSizeMax", legacy.get("m_MaxSize", 72)))
        )
        initial = low, high
        best = low
        limit = min(50, max(0, data.get("m_charWidthMaxAdj", 0)))

        mono = not legacy and shape_policy(data).get("monoAutoSize") is True
        if mono and layout_width is not None:
            # Rounding both edges can make adjacent widths share a pixel box.
            w = max(0.001, layout_width)
        # TMP first tries to shrink an unbreakable word. Character wrapping
        # is its fallback after it has exhausted the available size range.
        word = mono and re.fullmatch(r"[A-Za-z0-9_]+", str(data.get("m_text") or ""))
        fitting = dict(data, m_enableWordWrapping=False) if word else data

        def fits(candidate, compression):
            _, _, trial, widths = measure_lines(
                dict(fitting, m_fontSize=candidate / scale),
                w / compression,
                scale,
                custom,
                [],
                path,
            )
            return (
                max(widths) * compression <= w
                and block_height(data, candidate, trial) <= h
            )

        while low <= high:
            mid = (low + high) // 2
            if fits(mid, 1 - limit / 100):
                best = mid
                low = mid + 1
            else:
                high = mid - 1
        reason = (
            "maximum"
            if best == initial[1]
            else "minimum"
            if best == initial[0]
            else "fit"
        )
        if mono and best < initial[1]:
            style = data.get("_preview_style", {})
            # Reproduce a saturated width iteration only for horizontal
            # pressure. Never suppress a normal height-driven reduction.
            cap = initial[1]
            _, _, _, natural = measure_lines(
                dict(data, m_fontSize=cap / scale, m_enableWordWrapping=False),
                math.inf,
                scale,
                custom,
                [],
                path,
            )
            if (
                (word or not data.get("m_enableWordWrapping", True))
                and mono_width_stalls(limit)
                and max(natural, default=0) * (1 - limit / 100) > w
                and cap <= h
            ):
                best = cap
                reason = "width-iteration-limit"
            elif style.get("atlas") or style.get("units"):
                # TMP advances in 0.05 point steps, independent of Canvas scale.
                lo = math.ceil(best * 20 / scale)
                hi = math.floor(min(initial[1], best + 1) * 20 / scale)
                while lo <= hi:
                    step = (lo + hi) // 2
                    candidate = step * scale / 20
                    if fits(candidate, 1 - limit / 100):
                        best = candidate
                        reason = "fit"
                        lo = step + 1
                    else:
                        hi = step - 1
        if limit > 0 and not fits(best, 1):
            # TMP applies delta compression in percentage steps before reducing size.
            lo, hi = 1, math.ceil(limit)
            while lo < hi:
                mid = (lo + hi) // 2
                if fits(best, 1 - mid / 100):
                    hi = mid
                else:
                    lo = mid + 1
            ratio = 1 - min(lo, limit) / 100
        data = dict(data, m_fontSize=best / scale)
    font, px, lines, lengths = measure_lines(
        data, w / ratio, scale, custom, warnings, path
    )
    if ratio != 1:
        lengths = [length * ratio for length in lengths]
        for line in lines:
            line[:] = [(c, rgba, a * ratio) for c, rgba, a in line]
    stride = line_step(data, px)
    if not legacy and data.get("m_text") in ("", None):
        lines, lengths = [], []
    over_x = max(lengths, default=0) - w
    exact_height = layout_height is not None and not legacy
    over_y = block_height(data, px, lines) - (layout_height if exact_height else h)
    vertical_overflow = over_y > (0.001 if exact_height else (0 if legacy else 1))
    # Rounded RectTransform edges carry up to one pixel of uncertainty.
    overflow = vertical_overflow or over_x > (0 if legacy else 1)
    mode = data.get("m_overflowMode", 0)
    before = sum(len(line) for line in lines)
    ellipsis = False
    if diagnostics is not None:
        diagnostics.update(fontSize=round(px / scale, 3), requestedFontSize=requested)
    if diagnostics is not None and not legacy:
        diagnostics["tmp"] = dict(
            requestedFontSize=requested,
            fontSize=round(px / scale, 3),
            sizeReason=reason,
            widthScale=round(ratio, 4),
            overflowMode=mode,
            **font_evidence(lines),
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
    if overflow and lines:
        warnings.append(
            warning(
                path + ": approximate text exceeds rect", "text-overflow", path, "Text"
            )
        )
        if mode in (1, 3):
            boxes = line_boxes(data, px, lines)
            count = max(
                1,
                next(
                    (i for i, row in enumerate(boxes) if sum(row) > h + 1e-6),
                    len(boxes),
                ),
            )
            count = min(
                count, next((i + 1 for i, n in enumerate(lengths) if n > w), len(lines))
            )
            lines, lengths = lines[:count], lengths[:count]
            last = lines[-1]
            extra = 0
            if mode == 1:
                dot, extra = select_glyph(
                    "…", px, False, font, font, data.get("_preview_style", {}), custom
                )
                extra *= ratio
            fill = last[-1][1] if last else (255, 255, 255, 255)
            while last and lengths[-1] + extra > w:
                last.trailing = 0
                lengths[-1] -= last.pop()[2]
            if h + 1e-6 < sum(boxes[0]):
                lines, lengths = [], []
            elif mode == 1 and extra <= w:
                ellipsis = True
                last.append((dot, fill, extra))
                lengths[-1] += extra
    if diagnostics is not None and not legacy:
        visible = sum(len(line) for line in lines) - int(ellipsis)
        diagnostics["tmp"].update(
            measuredLines=diagnostics["tmp"]["lines"],
            lines=len(lines),
            visibleLines=len(lines),
            truncated=visible < before,
            ellipsis=ellipsis,
            firstLostCluster=visible if visible < before else None,
        )
        if mode in (1, 3) and visible < before:
            # TMP terminates the mesh at the truncation marker. Lost content
            # remains reportable separately from isTextOverflowing.
            diagnostics["tmp"]["overflowFlag"] = False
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
    layout_width=None,
    _without=None,
):
    requested_size = size
    margin = data.get("m_margin", {})
    l, t, r, b = (round(scale * margin.get(k, 0)) for k in "xyzw")
    w, h = size[0] - l - r, size[1] - t - b
    if min(w, h) <= 0:
        image = Image.new("RGBA", size)
        return (image, 0, 0) if positioned else image
    if diagnostics is None and data.get("m_charWidthMaxAdj"):
        diagnostics = {}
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
        None
        if layout_width is None
        else layout_width - scale * (margin.get("x", 0) + margin.get("z", 0)),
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
            warnings.append(
                warning(
                    path + ": legacy vertical overflow truncated text",
                    "text-overflow",
                    path,
                    "Text",
                )
            )
            lines, lengths = lines[:visible], lengths[:visible]
    boxes = line_boxes(data, px, lines)
    total = sum(boxes[-1]) if boxes else 0.0
    # TMP Overflow expands glyph geometry without resizing the layout rect.
    dx = dy = 0
    if positioned and not legacy and data.get("m_overflowMode", 0) == 0:
        dx = math.ceil(max(0, max(lengths, default=0) - w))
        dy = math.ceil(max(0, total - h))
        size = size[0] + 2 * dx, size[1] + 2 * dy
        if size[0] * size[1] > 32000000:
            raise ValueError("Text overflow exceeds pixel budget")
        l += dx
        t += dy
    detail = diagnostics.get("tmp") if diagnostics is not None else None
    ratio = detail["widthScale"] if detail else 1
    surface = math.ceil(size[0] / ratio), size[1]
    if surface[0] * surface[1] > 32000000:
        raise ValueError("Adjusted text exceeds pixel budget")
    image = Image.new("RGBA", surface)
    draw = ImageDraw.Draw(image)
    ax, ay = alignment(data)
    text_top = t + (h - total) * ay
    # Native line baselines are relative to the floating RectTransform.
    # Preserve raster alignment when its independently rounded edges disagree.
    baseline_delta = 0.0
    if layout_height is not None and not legacy:
        margin_top = scale * margin.get("y", 0)
        inner_height = layout_height - margin_top - scale * margin.get("w", 0)
        baseline_delta = margin_top - round(margin_top) + (inner_height - h) * ay
    style = data.get("_preview_style", {})
    baseline = style.get("baseline")
    anchor_mode = "lm" if baseline is None else "ls"
    flags = data.get("m_fontStyle", legacy.get("m_FontStyle", 0))
    flags &= ~{"bold": 1, "italic": 2, "underline": 4, "strike": 64}.get(_without, 0)
    weight = round(px * style.get("bold", 0)) if flags & 1 else 0
    outline = style.get("outline") if _without != "outline" else None
    shadow = style.get("shadow") if _without != "shadow" else None
    records = []
    sprites = {}
    line_baselines = []
    for line, length, (top, ascent, descent) in zip(lines, lengths, boxes):
        y = text_top + top + ascent
        x = (l + (w - length) * ax) / ratio
        line_start = x
        line_baselines.append(y)
        if detail and len(records) < 64:
            base = y
            records.append(
                dict(
                    firstCluster=line.first_cluster,
                    lastCluster=line.first_cluster + len(line) - 1,
                    firstCharacter=line.first_character,
                    lastCharacter=line.first_character
                    + sum(len(c) for c, *_ in line)
                    + line.trailing
                    - 1,
                    x=round(x * ratio - dx, 3),
                    baseline=round(base - dy + baseline_delta, 3),
                    pixelBaseline=round(base - dy, 3),
                    ascent=round(ascent, 3),
                    descent=round(descent, 3),
                    advance=round(length, 3),
                )
            )
        options = {}
        shaped = shaped_line(line, policy=shape_policy(data))
        if shaped:
            run, face, fill, options = shaped
            if detail:
                detail["shaping"] = {"engine": "RAQM", **options}
            line = [(Glyph(run, font=face, size=px), fill, length)]
        for c, fill, advance in line:
            if c in ("\u200b", "\u2060", "\ufeff"):
                x += advance / ratio
                continue
            actual = getattr(c, "size", px)
            baseline_y = y + getattr(c, "shift", 0)
            if baseline is None:
                # Pillow middle-anchor compensation for fonts without TMP face data.
                baseline_y -= 0.3 * actual
            sprite = getattr(c, "sprite", None)
            if sprite:
                source, rect, _, sw, sh, sx, sy = sprite
                dims = max(1, round(actual * sw)), max(1, round(actual * sh))
                key = (sprite, dims)
                if key not in sprites:
                    with Image.open(source) as raw:
                        if (
                            raw.width * raw.height > 32_000_000
                            or sum(k[1][0] * k[1][1] for k in sprites)
                            + dims[0] * dims[1]
                            > 4_000_000
                        ):
                            raise ValueError("Inline sprites exceed pixel budget")
                        if rect:
                            rx, ry, rw, rh = rect
                            if rx + rw > raw.width or ry + rh > raw.height:
                                warnings.append(
                                    warning(
                                        f"{path}: inline sprite outside sheet",
                                        "texture-unresolved",
                                        path,
                                        "Text",
                                    )
                                )
                                x += advance / ratio
                                continue
                            raw = raw.crop(
                                (rx, raw.height - ry - rh, rx + rw, raw.height - ry)
                            )
                        sprites[key] = raw.convert("RGBA").resize(dims)
                tile = sprites[key]
                if fill[3] < 255:
                    tile = tile.copy()
                    tile.putalpha(
                        tile.getchannel("A").point(lambda v: v * fill[3] / 255)
                    )
                image.alpha_composite(
                    tile,
                    (
                        round(x + sx * actual),
                        round(y + (getattr(c, "shift", 0) - sy * actual)),
                    ),
                )
                x += advance / ratio
                continue
            face = getattr(c, "font", font)
            atlas = getattr(c, "atlas", None)
            display = getattr(c, "display", str(c))
            stroke = max(
                weight, round(actual * 0.035) if getattr(c, "heavy", False) else 0
            )
            if _without == "bold":
                stroke = 0
            if flags & (4 | 64):
                glyph_base = (
                    baseline_y if baseline is not None else baseline_y + actual * 0.38
                )
                for flag, offset in ((4, 0.08), (64, -0.28)):
                    if flags & flag:
                        ypos = round(glyph_base + actual * offset)
                        draw.line(
                            (x, ypos, x + advance / ratio, ypos),
                            fill=fill,
                            width=max(1, round(actual * 0.055)),
                        )
            if atlas and atlas.paint(
                image,
                c,
                x,
                baseline_y,
                actual,
                fill,
                stroke=stroke,
                outline=outline,
                shadow=shadow,
            ):
                x += advance / ratio
                continue
            if shadow:
                color, width, sx, sy = shadow
                draw.text(
                    (x + sx * actual, baseline_y + sy * actual),
                    display,
                    font=face,
                    fill=color,
                    stroke_width=round(width * actual),
                    anchor=anchor_mode,
                    **options,
                )
            if outline:
                edge, extent = outline
                draw.text(
                    (x, baseline_y),
                    display,
                    font=face,
                    fill=edge,
                    anchor=anchor_mode,
                    **options,
                    stroke_width=stroke + max(1, round(extent * actual)),
                )
            draw.text(
                (x, baseline_y),
                display,
                font=face,
                fill=fill,
                anchor=anchor_mode,
                **options,
                stroke_width=stroke,
            )
            x += advance / ratio
        if flags & 2 and line:
            # Shear about the baseline after measuring so padding and advances
            # remain independent of italic ink.
            base = line_baselines[-1]
            a = max(0, math.floor(line_start - px))
            b = max(0, math.floor(base - px))
            right = min(surface[0], math.ceil(line_start + length / ratio + px))
            bottom = min(surface[1], math.ceil(base + px * 0.25))
            if a < right and b < bottom:
                patch = image.crop((a, b, right, bottom))
                image.paste(
                    patch.transform(
                        patch.size,
                        Image.Transform.AFFINE,
                        (1, 0.18, -0.18 * (base - b), 0, 1, 0),
                        resample=Image.Resampling.BILINEAR,
                    ),
                    (a, b),
                )
    if surface != size:
        image = image.resize(size, Image.Resampling.BILINEAR)
    if "face" in style:
        from PIL import ImageChops

        image = ImageChops.multiply(image, Image.new("RGBA", size, style["face"]))
    if detail:
        ink = image.getbbox()
        detail["inkBounds"] = (
            [ink[0] - dx, ink[1] - dy, ink[2] - ink[0], ink[3] - ink[1]]
            if ink
            else None
        )
        for i, record in enumerate(records):
            row_top = boxes[i][0]
            top = max(0, round(text_top + row_top) if i else 0)
            bottom = min(
                size[1],
                round(text_top + boxes[i + 1][0]) if i + 1 < len(boxes) else size[1],
            )
            bounds = (
                image.crop((0, top, size[0], bottom)).getbbox()
                if top < bottom
                else None
            )
            record["inkBounds"] = (
                [
                    bounds[0] - dx,
                    bounds[1] + top - dy,
                    bounds[2] - bounds[0],
                    bounds[3] - bounds[1],
                ]
                if bounds
                else None
            )
        if (
            records
            and len(lines) == len(records)
            and detail["truncated"]
            and detail["overflowMode"] in (1, 3)
        ):
            # TMP inserts an end-of-text marker following a truncated run.
            # Keep original glyph positions separate from the native line index.
            final = records[-1]
            final["lastSourceCharacter"] = final["lastCharacter"] - int(
                detail["ellipsis"]
            )
            final["lastCharacter"] += 1
            final["terminalMarker"] = True
        detail["lineMetrics"] = records
        detail["paintEffects"] = [
            k
            for k, flag in (
                ("bold", flags & 1),
                ("italic", flags & 2),
                ("underline", flags & 4),
                ("strike", flags & 64),
                ("outline", outline),
                ("shadow", shadow),
            )
            if flag
        ]
        detail["lineMetricsTruncated"] = len(lines) > len(records)
        if style.get("effect_evidence") and _without is None and detail["paintEffects"]:
            if size[0] * size[1] > 1_000_000:
                detail["effectEvidenceSkipped"] = "pixel-budget"
            else:
                from PIL import ImageChops

                evidence = {}
                for effect in detail["paintEffects"]:
                    witness = {}
                    result = paint_text(
                        data,
                        requested_size,
                        scale,
                        custom,
                        [],
                        path,
                        positioned=positioned,
                        diagnostics=witness,
                        layout_height=layout_height,
                        layout_width=layout_width,
                        _without=effect,
                    )
                    other = result[0] if positioned else result
                    bands = ImageChops.difference(image, other).split()
                    mask = ImageChops.lighter(
                        ImageChops.lighter(*bands[:2]), ImageChops.lighter(*bands[2:])
                    )
                    alternate = witness["tmp"]
                    layout_delta = max(
                        (
                            abs(a["advance"] - b["advance"])
                            for a, b in zip(records, alternate["lineMetrics"])
                        ),
                        default=0,
                    )
                    evidence[effect] = {
                        "changedPixels": size[0] * size[1] - mask.histogram()[0],
                        "withoutInkBounds": alternate["inkBounds"],
                        "advanceDelta": round(layout_delta, 3),
                        "lineDelta": detail["lines"] - alternate["lines"],
                    }
                detail["effectDeltas"] = evidence
    return (image, -dx, -dy) if positioned else image


def resolve_style(index, guid, material):
    """Use TMP source font and face metrics without loading the serialized atlas."""
    asset = index.get(guid)
    if not asset or asset.suffix.lower() != ".asset":
        return {}
    with asset.open("rb") as stream:
        text = stream.read(512 * 1024).decode("utf8", "ignore")
    match = re.search(r"(?m)^\s*m_SourceFontFileGUID:\s*([a-f0-9]{32})", text)
    table = re.search(
        r"(?m)^ *m_FallbackFontAssetTable: *([^\n]*(?:\n *-[^\n]*)*)", text
    )
    style = (
        {"fallback_guids": re.findall(r"guid: *([a-f0-9]{32})", table[1])[:32]}
        if table
        else {}
    )
    if not match:
        match = re.search(r"m_SourceFontFile:\s*\{[^}]*guid:\s*([a-f0-9]{32})", text)
    font = index.get(match[1]) if match else None
    if font and font.suffix.lower() in (".ttf", ".otf", ".ttc"):
        style["font"] = str(font)
        if re.search(r"(?m)^ *m_AtlasPopulationMode: *[12]", text):
            style["origin"] = "dynamic-source"

    def number(field, default):
        m = re.search(r"(?m)^\s*(?:- )?" + field + r":\s*(-?\d+(?:\.\d+)?)", text)
        return float(m[1]) if m else default

    point = number("m_PointSize", 0)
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
            edge = re.search(r"_OutlineColor: \{([^}]+)\}", text)
            if edge and number("_OutlineWidth", 0) > 0:
                color = tuple(
                    max(0, min(255, round(float(v.split(":")[1]) * 255)))
                    for v in edge[1].split(",")
                )
                thickness = (
                    number("_OutlineWidth", 0)
                    * number("_GradientScale", 1)
                    * number("_ScaleRatioA", 1)
                    / (2 * point)
                )
                if len(color) == 4 and color[3] > 0:
                    style["outline"] = color, min(0.5, thickness)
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
