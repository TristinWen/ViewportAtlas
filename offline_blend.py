"""Alpha compositing in the source project's working color space."""

import re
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


def linear_over(foreground, background):
    import numpy as np

    table = np.arange(256, dtype=np.float32) / 255
    decode = np.where(table <= 0.04045, table / 12.92, ((table + 0.055) / 1.055) ** 2.4)
    src = np.asarray(foreground)
    dst = np.asarray(background)
    a = table[src[:, :, 3:]]
    b = table[dst[:, :, 3:]] * (1 - a)
    rgb = (decode[src[:, :, :3]] * a + decode[dst[:, :, :3]] * b) / np.maximum(
        a + b, 1e-8
    )
    encoded = np.where(rgb <= 0.0031308, rgb * 12.92, 1.055 * rgb ** (1 / 2.4) - 0.055)
    return Image.fromarray(
        np.rint(np.concatenate([encoded, a + b], axis=2) * 255)
        .clip(0, 255)
        .astype(np.uint8)
    )
