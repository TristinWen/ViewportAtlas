"""Compose 2D RectTransform matrices in screen space before rasterizing."""

import math
from PIL import Image

IDENTITY = (1, 0, 0, 0, 1, 0)


def compose(parent, rect, left, top, width, height):
    rotation = rect.get("m_LocalRotation", {})
    scale = rect.get("m_LocalScale", {})
    angle = -2 * math.atan2(rotation.get("z", 0), rotation.get("w", 1))
    sx, sy = scale.get("x", 1), scale.get("y", 1)
    if not angle and sx == sy == 1:
        return parent
    x = left + width * rect["m_Pivot"]["x"]
    y = top + height * (1 - rect["m_Pivot"]["y"])
    c, s = math.cos(angle), math.sin(angle)
    a, b, d, e = c * sx, -s * sy, s * sx, c * sy
    tx, ty = x - a * x - b * y, y - d * x - e * y
    u, v, w, p, q, r = parent
    return (
        u * a + v * d,
        u * b + v * e,
        u * tx + v * ty + w,
        p * a + q * d,
        p * b + q * e,
        p * tx + q * ty + r,
    )


def envelope(matrix, x, y, w, h):
    if matrix == IDENTITY:
        return [x, y, w, h]
    a, b, c, d, e, f = matrix
    corners = [
        (a * i + b * j + c, d * i + e * j + f) for i in (x, x + w) for j in (y, y + h)
    ]
    xx, yy = zip(*corners)
    l, t = round(min(xx)), round(min(yy))
    return [l, t, round(max(xx)) - l, round(max(yy)) - t]


def warp(image, matrix, x, y, region):
    a, b, c, d, e, f = matrix
    l, t, w, h = region
    det = a * e - b * d
    if w * h > 32000000:
        raise ValueError("Transform exceeds pixel budget")
    if abs(det) < 1e-9 or min(w, h) <= 0:
        return None
    u, v, p, q = e / det, -b / det, -d / det, a / det
    return image.transform(
        (w, h),
        Image.Transform.AFFINE,
        (u, v, (l - c) * u + (t - f) * v - x, p, q, (l - c) * p + (t - f) * q - y),
        Image.Resampling.BILINEAR,
    )
