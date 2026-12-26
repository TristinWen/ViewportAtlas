"""Alpha compositing in the source project's working color space."""

import re
from functools import lru_cache
from PIL import Image


def linear_project(root):
    settings = root / "ProjectSettings/ProjectSettings.asset"
    if not settings.is_file() or not settings.resolve().is_relative_to(root):
        return False
    with settings.open("rb") as f:
        return bool(re.search(rb"(?m)^\s*m_ActiveColorSpace:\s*1\s*$", f.read(262144)))


def over(canvas, layer, dest, source, linear):
    if not linear:
        canvas.alpha_composite(layer, dest, source)
        return
    x, y = dest
    l, t, r, b = source
    # A solid scrim over a uniform canvas needs just one transfer.
    if (b - t) * (r - l) >= 65536:
        solid = layer.getcolors(1)
        if solid:
            color = solid[0][1]
            if not color[3]:
                return
            if color[3] == 255:
                canvas.paste(color, (x, y, x + r - l, y + b - t))
                return
            base = canvas.getcolors(1)
            if base and base[0][1][3] == 255:
                pixel = reference_over(
                    Image.new("RGBA", (1, 1), color),
                    Image.new("RGBA", (1, 1), base[0][1]),
                )
                canvas.paste(pixel.getpixel((0, 0)), (x, y, x + r - l, y + b - t))
                return
    for offset in range(0, b - t, 128):
        rows = min(128, b - t - offset)
        fg = layer.crop((l, t + offset, r, t + offset + rows))
        lo, hi = fg.getchannel("A").getextrema()
        if hi == 0:
            continue
        if lo != 255:
            bg = canvas.crop((x, y + offset, x + r - l, y + offset + rows))
            if bg.getbbox():
                fg = linear_over(fg, bg)
        canvas.paste(fg, (x, y + offset))


@lru_cache(maxsize=1)
def opaque_table():
    """All 8-bit alpha/source/destination triples, generated with the reference math."""
    import numpy as np

    ramp, decode = transfer()
    table = np.empty((256, 256, 256), dtype=np.uint8)
    for alpha in range(256):
        a = ramp[alpha]
        rgb = decode[:, None] * a + decode[None, :] * (np.float32(1) - a)
        table[alpha] = np.rint(encode(rgb) * 255).clip(0, 255).astype(np.uint8)
    return table


@lru_cache(maxsize=64)
def solid_map(color):
    ramp = Image.frombytes("L", (256, 1), bytes(range(256)))
    dst = Image.merge("RGBA", (ramp, ramp, ramp, Image.new("L", ramp.size, 255)))
    result = reference_over(Image.new("RGBA", dst.size, color), dst)
    return [v for band in result.split() for v in band.tobytes()]


def linear_over(foreground, background):
    if background.getchannel("A").getextrema() != (255, 255):
        return reference_over(foreground, background)
    if foreground.width * foreground.height >= 4096:
        colors = foreground.getcolors(1)
        if colors:
            return background.point(solid_map(colors[0][1]))
    if (
        foreground.width * foreground.height < 4096
        and not opaque_table.cache_info().currsize
    ):
        return reference_over(foreground, background)
    import numpy as np

    src = np.asarray(foreground)
    dst = np.asarray(background)
    lut = opaque_table()
    if src.size >= 65536:
        a = src[:, :, 3]
        partial = (a > 0) & (a < 255)
        if np.count_nonzero(partial) * 4 < a.size:
            # Copy opaque and transparent runs directly. Only edge pixels
            # require the linear-light lookup on an opaque destination.
            ids = np.flatnonzero(partial)
            fg = src.reshape(-1, 4)
            bg = dst.reshape(-1, 4)
            out = bg.copy()
            opaque = a.ravel() == 255
            np.copyto(out.view("V4").ravel(), fg.view("V4").ravel(), where=opaque)
            if ids.size:
                active = fg[ids]
                out[ids, :3] = lut[active[:, 3, None], active[:, :3], bg[ids, :3]]
            return Image.fromarray(out.reshape(src.shape))
    out = np.empty_like(src)
    lut = lut.reshape(-1)
    alpha = np.left_shift(src[:, :, 3], 16, dtype=np.int32)
    for channel in range(3):
        index = np.left_shift(src[:, :, channel], 8, dtype=np.int32)
        index |= alpha
        index |= dst[:, :, channel]
        out[:, :, channel] = lut[index]
    out[:, :, 3] = 255
    return Image.fromarray(out)


def reference_over(foreground, background):
    import numpy as np

    table, decode = transfer()
    src = np.asarray(foreground)
    dst = np.asarray(background)
    a = table[src[:, :, 3:]]
    b = table[dst[:, :, 3:]] * (1 - a)
    rgb = (decode[src[:, :, :3]] * a + decode[dst[:, :, :3]] * b) / np.maximum(
        a + b, 1e-8
    )
    encoded = encode(rgb)
    return Image.fromarray(
        np.rint(np.concatenate([encoded, a + b], axis=2) * 255)
        .clip(0, 255)
        .astype(np.uint8)
    )


@lru_cache(maxsize=1)
def transfer():
    import numpy as np

    table = np.arange(256, dtype=np.float32) / 255
    decode = np.where(table <= 0.04045, table / 12.92, ((table + 0.055) / 1.055) ** 2.4)
    return table, decode


def encode(rgb):
    import numpy as np

    return np.where(rgb <= 0.0031308, rgb * 12.92, 1.055 * rgb ** (1 / 2.4) - 0.055)


def check_contrast(node, canvas, layer, dest, source, linear, threshold):
    """Optional contrast estimate measured on the actual painted background."""
    if not threshold:
        return
    import numpy as np

    left, top = dest
    x, y, r, b = source
    width, height = r - x, b - y
    if min(width, height) <= 0:
        return
    evidence = {"threshold": threshold, "status": "review"}
    node["contrast"] = evidence
    # Sample the glyph cores only. Weak antialiasing at a high-contrast edge
    # should not manufacture a low-contrast finding.
    if width * height > 4_000_000:
        evidence["reason"] = "region-budget"
        return
    fg = layer.crop(source)
    alpha = np.asarray(fg.getchannel("A"))
    selected = alpha >= max(32, int(alpha.max()) * 0.8)
    if not np.any(selected):
        evidence["reason"] = "no-glyph-core"
        return
    bg = canvas.crop((left, top, left + width, top + height))
    if np.any(np.asarray(bg.getchannel("A"))[selected] < 255):
        evidence["reason"] = "transparent-background"
        return
    actual = bg.copy()
    over(actual, fg, (0, 0), (0, 0, width, height), linear)
    decode = transfer()[1]
    coeff = np.asarray((0.2126, 0.7152, 0.0722), dtype=np.float32)

    def luminance(image):
        return decode[np.asarray(image)[:, :, :3][selected]] @ coeff

    a, c = luminance(bg), luminance(actual)
    contrast = (np.maximum(a, c) + 0.05) / (np.minimum(a, c) + 0.05)
    score = float(np.percentile(contrast, 10))
    evidence.update(
        ratioP10=round(score, 3),
        samplePixels=len(contrast),
        status="low" if score < threshold else "ok",
    )
