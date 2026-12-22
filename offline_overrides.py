"""Resolve external RectTransform values before layout, isolated per frame."""

from copy import copy
from math import isfinite

FIELDS = {
    k[0].lower() + k[1:]: "m_" + k
    for k in ("AnchorMin", "AnchorMax", "Pivot", "SizeDelta", "AnchoredPosition")
}
FIELDS["scale"] = "m_LocalScale"


def compile_rules(view, rules):
    if not isinstance(rules, list):
        raise ValueError("overrides must be an array")
    keys = {r["m_GameObject"]["fileID"]: k for k, r in view.rects.items()}
    result = []
    for rule in rules:
        if (
            not isinstance(rule, dict)
            or not isinstance(rule.get("path"), str)
            or not rule["path"]
        ):
            raise ValueError("Each override needs a path")
        path = rule["path"]
        key = keys.get(view.locate(path))
        if key is None:
            raise ValueError("No RectTransform at " + path)
        when = rule.get("when", {})
        if (
            not isinstance(when, dict)
            or when.keys() - {"orientation", "width", "height"}
            or when.get("orientation", "portrait") not in ("portrait", "landscape")
        ):
            raise ValueError("Invalid override condition at " + path)
        for dim in ("width", "height"):
            if dim in when and (type(when[dim]) is not int or when[dim] <= 0):
                raise ValueError("Invalid " + dim + " at " + path)
        patch = {}
        for field, value in rule.items():
            if field in ("path", "when"):
                continue
            if (
                field not in FIELDS
                or not isinstance(value, list)
                or len(value) != (3 if field == "scale" else 2)
                or not all(
                    type(n) in (int, float) and abs(n) <= 1e7 and isfinite(n)
                    for n in value
                )
            ):
                raise ValueError(f"Invalid override {field} at {path}")
            patch[FIELDS[field]] = dict(zip("xyz", value))
        if not patch:
            raise ValueError("Empty override at " + path)
        result.append((key, when.copy(), patch))
    return result


def for_frame(view, w, h):
    frame = copy(view)
    frame.rects = view.rects.copy()
    screen = dict(width=w, height=h, orientation="landscape" if w >= h else "portrait")
    for key, when, patch in view.overrides:
        if all(screen[k] == v for k, v in when.items()):
            rect = frame.rects[key]
            frame.rects[key] = rect | patch
            if rect is frame.root:
                frame.root = frame.rects[key]
    frame.overrides = []
    return frame
