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
        ranges = foreground.getextrema()
        if all(low == high for low, high in ranges):
            return background.point(solid_map(tuple(low for low, _ in ranges)))
    if (
        foreground.width * foreground.height < 4096
        and not opaque_table.cache_info().currsize
    ):
        return reference_over(foreground, background)
    import numpy as np

    src = np.asarray(foreground)
    dst = np.asarray(background)
    out = np.empty_like(src)
    lut = opaque_table()
    for channel in range(3):
        out[:, :, channel] = lut[src[:, :, 3], src[:, :, channel], dst[:, :, channel]]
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
