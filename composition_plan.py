"""Translate shared scene data to a compact list of editor operations."""

import json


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


def operations(root, data, w, h):
    ops = []
    screen = dict(width=w, height=h, orientation="landscape" if w >= h else "portrait")

    def emit(cmd, *values):
        ops.append([cmd, *map(str, values)])

    def layout(name, fields):
        emit("layout", name, fields["axis"], fields.get("spacing", 0))

    def visit(spec, depth):
        if depth > 16:
            raise ValueError("Composition depth exceeded")
        for name, fields in spec.get("layouts", {}).items():
            layout(name, fields)
        for name, fields in spec.get("nodes", {}).items():
            if not isinstance(fields, dict):
                fields = {"text": fields}
            for key, value in fields.items():
                if key == "image":
                    value = unity_path(root, value)
                elif key == "scroll":
                    emit(key, name, *value)
                    continue
                elif key in ("active", "ignoreParentGroups"):
                    value = int(bool(value))
                elif key not in ("groupAlpha", "text"):
                    raise ValueError(f"Unsupported native field: {key}")
                emit(key, name, value)
        for rule in spec.get("overrides", []):
            if all(screen[k] == v for k, v in rule.get("when", {}).items()):
                for key, value in rule.items():
                    if key not in ("path", "when"):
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
