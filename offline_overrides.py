"""Resolve external RectTransform values before layout, isolated per frame."""

from atlas_devices import condition, matches, ordered
from copy import copy
from math import isfinite

FIELDS = {
    k[0].lower() + k[1:]: "m_" + k
    for k in ("AnchorMin", "AnchorMax", "Pivot", "SizeDelta", "AnchoredPosition")
}
FIELDS["scale"] = "m_LocalScale"
PROPERTIES = {"active", "interactable", "fontSize", "spacing", "padding"}


def validate_property(name, value):
    if name in ("active", "interactable"):
        if type(value) not in (bool, int) or value not in (0, 1):
            raise ValueError("Expected boolean " + name)
    elif name == "padding":
        if (
            not isinstance(value, list)
            or len(value) != 4
            or any(type(v) is not int or abs(v) > 100000 for v in value)
        ):
            raise ValueError("Expected padding [left,top,right,bottom]")
    elif name in ("fontSize", "spacing"):
        if (
            type(value) not in (float, int)
            or not -100000 <= value <= 100000
            or (name == "fontSize" and not 0 < value <= 2048)
        ):
            raise ValueError("Invalid " + name)
    else:
        raise ValueError("Unknown property " + name)


def set_property(frame, obj, name, value):
    validate_property(name, value)
    if name == "active":
        frame.objects[obj] = dict(frame.objects[obj], m_IsActive=bool(value))
    elif name == "interactable":
        if obj not in frame.controls:
            raise ValueError("interactable requires a control")
        frame.controls[obj] = dict(
            frame.controls[obj], m_Interactable=bool(value), _disabled=not value
        )
    elif name == "fontSize":
        if obj not in frame.texts:
            raise ValueError("fontSize requires a text node")
        text = frame.texts[obj]
        if "m_FontData" in text:
            frame.texts[obj] = dict(
                text, m_FontData=dict(text["m_FontData"], m_FontSize=value)
            )
        else:
            frame.texts[obj] = dict(text, m_fontSize=value)
    else:
        if obj not in frame.groups:
            raise ValueError(name + " requires a layout group")
        if name == "spacing":
            if "m_CellSize" in frame.groups[obj]:
                raise ValueError("spacing requires a linear group")
            frame.groups[obj] = dict(frame.groups[obj], m_Spacing=value)
        else:
            frame.groups[obj] = dict(
                frame.groups[obj],
                m_Padding=dict(zip(("m_Left", "m_Top", "m_Right", "m_Bottom"), value)),
            )


def compile_rules(view, rules):
    if not isinstance(rules, list):
        raise ValueError("overrides must be an array")
    keys = {r["m_GameObject"]["fileID"]: k for k, r in view.rects.items()}
    result = []
    for rule in ordered(rules):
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
        when = condition(rule.get("when", {}))
        patch, props = {}, {}
        for field, value in rule.items():
            if field in ("path", "when", "priority"):
                continue
            if field in PROPERTIES:
                validate_property(field, value)
                props[field] = value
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
        if not patch and not props:
            raise ValueError("Empty override at " + path)
        result.append((key, when.copy(), patch, props))
    return result


def for_frame(view, w, h, device=None):
    frame = copy(view)
    frame.rects = view.rects.copy()
    frame.override_log = {}
    for field in ("objects", "controls", "groups", "texts"):
        setattr(frame, field, getattr(view, field).copy())
    for ordinal, (key, when, patch, props) in enumerate(view.overrides):
        if matches(when, w, h, device):
            rect = frame.rects[key]
            obj = rect["m_GameObject"]["fileID"]
            log = frame.override_log.setdefault(obj, [])
            changes = patch | props
            previous = {k for entry in log for k in entry["set"]}
            log.append(
                dict(
                    order=ordinal,
                    when=when,
                    set=changes,
                    conflicts=sorted(previous.intersection(changes)),
                    before={k: rect.get(k) for k in patch},
                )
            )
            for name, value in props.items():
                set_property(frame, obj, name, value)
            frame.rects[key] = rect | patch
            if rect is frame.root:
                frame.root = frame.rects[key]
    frame.overrides = []
    return frame
