"""Translate shared scene data to a compact list of editor operations."""

import json
from atlas_devices import matches, ordered
from offline_overrides import PROPERTIES, FIELDS, validate_property

NODE_FIELDS = PROPERTIES | {
    "text",
    "image",
    "scroll",
    "groupAlpha",
    "ignoreParentGroups",
    "state",
    "isOn",
    "value",
    "inputText",
}


def capabilities(data, strict=False):
    """Audit declared binding support without touching project assets."""
    result = []

    def record(path, field, native, offline):
        result.append(dict(path=path, field=field, native=native, offline=offline))
        if strict and not (native and offline):
            raise ValueError(f"Unsupported comparison field {field} at {path}")

    def visit(spec, prefix, depth, repeater=False):
        if depth > 16:
            raise ValueError("Composition depth exceeded")
        for name, fields in spec.get("nodes", {}).items():
            for field in fields if isinstance(fields, dict) else ("text",):
                record(
                    prefix + name,
                    field,
                    field in NODE_FIELDS,
                    field in ({"text", "image"} if repeater else NODE_FIELDS),
                )
        for rule in spec.get("overrides", []):
            for field in rule.keys() - {"path", "when", "priority"}:
                supported = field in FIELDS or field in PROPERTIES
                record(prefix + rule["path"], field, supported, supported)
        for row in spec.get("repeaters", []):
            for i, values in enumerate(row["items"]):
                visit(
                    {"nodes": values},
                    prefix + row["container"] + f"/[{i}]/",
                    depth + 1,
                    True,
                )
        for i, child in enumerate(spec.get("children" if depth else "composition", [])):
            visit(child, prefix + child["mount"] + f"/[mount:{i}]/", depth + 1)

    visit(data, "", 0)
    return result


def snapshot(data, w, h, device=None):
    """Resolved declarative property values and digest shared by both backends."""
    from hashlib import sha256

    def visit(spec):
        result = {
            k: v
            for k, v in spec.items()
            if k not in ("nodes", "overrides", "composition", "children")
        }
        nodes = {
            k: dict(v) if isinstance(v, dict) else {"text": v}
            for k, v in spec.get("nodes", {}).items()
        }
        for rule in ordered(spec.get("overrides", [])):
            if matches(rule.get("when", {}), w, h, device):
                nodes.setdefault(rule["path"], {}).update(
                    {
                        k: v
                        for k, v in rule.items()
                        if k not in ("path", "when", "priority")
                    }
                )
        result["nodes"] = nodes
        for key in ("composition", "children"):
            if key in spec:
                result[key] = [visit(child) for child in spec[key]]
        return result

    plan = visit(data)
    encoded = json.dumps(
        plan, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()
    return dict(plan=plan, digest=sha256(encoded).hexdigest())


def unity_path(root, name):
    path = (root / name).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"Missing project asset: {name}")
    parts = path.relative_to(root).parts
    if parts[0] == "Assets":
        return "/".join(parts)
    if parts[0] != "Packages" or len(parts) < 3:
        raise ValueError("Expected Assets or embedded Packages asset")
    meta = root / "Packages" / parts[1] / "package.json"
    if not meta.is_file() or not meta.resolve().is_relative_to(root):
        raise ValueError("Expected embedded package.json")
    return "/".join(
        ["Packages", json.loads(meta.read_text("utf-8-sig"))["name"], *parts[2:]]
    )


def operations(root, data, w, h, device=None):
    ops = []

    def emit(cmd, *values):
        ops.append([cmd, *map(str, values)])

    def layout(name, fields):
        emit("layout", name, fields["axis"], fields.get("spacing", 0))

    def property_op(name, key, value):
        if key in PROPERTIES:
            validate_property(key, value)
        if key == "image":
            value = unity_path(root, value)
        elif key in ("padding", "scroll"):
            return emit(key, name, *value)
        elif key in ("active", "ignoreParentGroups", "interactable", "isOn"):
            value = int(bool(value))
        elif key not in NODE_FIELDS:
            raise ValueError(f"Unsupported native field: {key}")
        emit(key, name, value)

    def visit(spec, depth):
        if depth > 16:
            raise ValueError("Composition depth exceeded")
        for name, fields in spec.get("layouts", {}).items():
            layout(name, fields)
        for name, fields in spec.get("nodes", {}).items():
            if not isinstance(fields, dict):
                fields = {"text": fields}
            for key, value in fields.items():
                property_op(name, key, value)
        for rule in ordered(spec.get("overrides", [])):
            if matches(rule.get("when", {}), w, h, device):
                for key, value in rule.items():
                    if key in PROPERTIES:
                        property_op(rule["path"], key, value)
                    elif key not in ("path", "when", "priority"):
                        if key not in FIELDS:
                            raise ValueError(f"Unsupported native override: {key}")
                        emit("rect", rule["path"], key, *value)
        for repeater in spec.get("repeaters", []):
            if "layout" in repeater:
                layout(repeater["container"], repeater["layout"])
            for i, fields in enumerate(repeater["items"]):
                emit(
                    "mount",
                    repeater["container"],
                    unity_path(root, repeater["template"]),
                    f"[{i}]",
                )
                visit({"nodes": fields}, depth + 1)
                emit("pop")
        slots = {}
        for child in spec.get("children" if depth else "composition", []):
            name = child["mount"]
            i = slots.get(name, 0)
            slots[name] = i + 1
            emit("mount", name, unity_path(root, child["prefab"]), f"[mount:{i}]")
            visit(child, depth + 1)
            if "fitHeight" in child:
                fit = child["fitHeight"]
                emit("fit", fit["from"], fit.get("inset", 0), fit.get("min", -1))
            emit("pop")

    visit(data, 0)
    return ops
