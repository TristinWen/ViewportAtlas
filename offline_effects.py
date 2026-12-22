"""UGUI mesh-effect and rectangular mask approximations."""

from PIL import Image, ImageChops

OUTLINE = "e19747de3f5aca642ab2be37e372fb86"
SHADOW = "cfabb0440166ab443bba8876756fdfa9"


def effect_layers(image, effect, scale):
    dist = effect["m_EffectDistance"]
    color = effect["m_EffectColor"]
    dx, dy = round(dist["x"] * scale), -round(dist["y"] * scale)
    shadow = Image.new("RGBA", image.size, tuple(round(color[k] * 255) for k in "rgba"))
    shadow.putalpha(image.getchannel("A").point(lambda a: a * color["a"]))
    offsets = [(dx, dy)]
    if effect["m_Script"]["guid"] == OUTLINE:
        offsets.extend([(dx, -dy), (-dx, dy), (-dx, -dy)])
    for x, y in offsets:
        yield shadow, x, y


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
