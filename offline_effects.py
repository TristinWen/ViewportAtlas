"""UGUI mesh-effect and rectangular mask approximations."""

from PIL import Image, ImageChops

OUTLINE = "e19747de3f5aca642ab2be37e372fb86"
SHADOW = "cfabb0440166ab443bba8876756fdfa9"


def effect_layers(image, effect, scale, matrix=None, graphic_alpha=None, group_alpha=1):
    """Compose UGUI mesh modifiers in component order, before applying masks.

    Keep an offset/color recipe for each pass. Generating one fresh layer at a
    time avoids retaining every intermediate copy of a large image.
    """
    effects = effect if isinstance(effect, (list, tuple)) else [effect]
    recipes = [(0, 0, None, 1, False)]
    a, b, c, d = matrix if matrix is not None else (1, 0, 0, 1)
    for item in effects:
        dist = item["m_EffectDistance"]
        color = item["m_EffectColor"]
        dx, dy = dist["x"] * scale, -dist["y"] * scale
        offsets = [(dx, dy)]
        if item["m_Script"]["guid"] == OUTLINE:
            offsets.extend([(dx, -dy), (-dx, dy), (-dx, -dy)])
        if len(recipes) * (1 + len(offsets)) > 128:
            raise ValueError("Stacked UI effects exceed layer budget")
        generated = []
        inherit = item.get("m_UseGraphicAlpha", 1)
        for x, y in offsets:
            for ox, oy, _, factor, ignore in recipes:
                generated.append(
                    (
                        ox + a * x + b * y,
                        oy + c * x + d * y,
                        color,
                        color["a"] * (factor if inherit else 1),
                        ignore or not inherit,
                    )
                )
        recipes = generated + recipes

    source = image.getchannel("A")
    raw = None
    for x, y, color, factor, ignore in recipes[:-1]:
        if ignore and raw is None:
            # Undo the graphic's own tint only. Texture coverage, antialiasing
            # and parent CanvasGroup alpha still apply.
            if graphic_alpha is None:
                raw = source.point(
                    lambda value: round(255 * group_alpha) if value else 0
                )
            elif graphic_alpha > 0:
                raw = source.point(
                    lambda value: min(255 * group_alpha, value / graphic_alpha)
                )
            else:
                raw = source
        shadow = Image.new(
            "RGBA", image.size, tuple(round(color[k] * 255) for k in "rgba")
        )
        shadow.putalpha(
            (raw if ignore else source).point(lambda opacity: opacity * factor)
        )
        yield shadow, round(x), round(y)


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
