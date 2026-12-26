"""UGUI mesh-effect and rectangular mask approximations."""

from PIL import Image, ImageChops

OUTLINE = "e19747de3f5aca642ab2be37e372fb86"
SHADOW = "cfabb0440166ab443bba8876756fdfa9"


def effect_layers(image, effect, scale, matrix=None):
    dist = effect["m_EffectDistance"]
    color = effect["m_EffectColor"]
    dx, dy = dist["x"] * scale, -dist["y"] * scale
    shadow = Image.new("RGBA", image.size, tuple(round(color[k] * 255) for k in "rgba"))
    alpha = image.getchannel("A")
    if not effect.get("m_UseGraphicAlpha", 1):
        # A flattened layer no longer separates texture alpha from vertex alpha.
        alpha = alpha.point(lambda a: 255 if a else 0)
    shadow.putalpha(alpha.point(lambda a: a * color["a"]))
    offsets = [(dx, dy)]
    if effect["m_Script"]["guid"] == OUTLINE:
        offsets.extend([(dx, -dy), (-dx, dy), (-dx, -dy)])
    for x, y in offsets:
        a, b, c, d = matrix if matrix is not None else (1, 0, 0, 1)
        # A downstream soft mask mutates alpha. Never reuse a masked offset.
        yield (
            shadow.copy() if len(offsets) > 1 else shadow,
            round(a * x + b * y),
            round(c * x + d * y),
        )


def rect_clip(region, clip, mask, scale):
    x, y, w, h = region
    pad = mask.get("m_Padding", {})
    l, b, r, t = [round(pad.get(k, 0) * scale) for k in "xyzw"]
    left, top, right, bottom = x + l, y + t, x + w - r, y + h - b
    rect = (
        max(left, clip[0]),
        max(top, clip[1]),
        min(right, clip[2]),
        min(bottom, clip[3]),
    )
    soft = mask.get("m_Softness", {})
    sx, sy = soft.get("x", 0) * scale, soft.get("y", 0) * scale
    if not (sx or sy) or rect[0] >= rect[2] or rect[1] >= rect[3]:
        return rect, None

    def ramp(start, end, lo, hi, fade):
        return bytes(
            round(255 * min(1, min(p - lo + 0.5, hi - p - 0.5) / fade))
            if fade > 0
            else 255
            for p in range(start, end)
        )

    a, b, c, d = rect
    size = (c - a, d - b)
    horizontal = Image.frombytes("L", (c - a, 1), ramp(a, c, left, right, sx)).resize(
        size
    )
    vertical = Image.frombytes("L", (1, d - b), ramp(b, d, top, bottom, sy)).resize(
        size
    )
    return rect, (ImageChops.multiply(horizontal, vertical), a, b)
