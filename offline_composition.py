"""Mount independent, read-only prefab instances into an offline scene."""

from offline_overrides import for_frame


def compose_tree(view, specs, depth=0, budget=None):
    if budget is None:
        budget = [500, 50000]
    if not isinstance(specs, list) or (specs and depth >= 16):
        raise ValueError("composition requires arrays with depth up to 16")
    for spec in specs:
        if not isinstance(spec, dict) or spec.keys() - {
            "mount",
            "prefab",
            "children",
            "nodes",
            "overrides",
        }:
            raise ValueError("Invalid composition entry")
        if not all(
            isinstance(spec.get(k), str) and spec[k] for k in ("mount", "prefab")
        ):
            raise ValueError("Each instance needs mount and prefab")
        target = view.locate(spec["mount"])
        path = (view.project / spec["prefab"]).resolve()
        if path.suffix != ".prefab" or not view.project_asset(path):
            raise ValueError("Expected project prefab under Assets or Packages")
        budget[0] -= 1
        if budget[0] < 0:
            raise ValueError("Too many composed instances")
        child = type(view)(view.project, path, view.font, view.index)
        budget[1] -= len(child.rects)
        if budget[1] < 0:
            raise ValueError("Composition exceeds node budget")
        fields = spec.get("nodes", {})
        if not isinstance(fields, dict):
            raise ValueError("nodes must be an object")
        child.configure(
            dict(
                nodes={
                    k: v if isinstance(v, dict) else {"text": v}
                    for k, v in fields.items()
                },
                overrides=spec.get("overrides", []),
            )
        )
        compose_tree(child, spec.get("children", []), depth + 1, budget)
        view.mounts[target].append(child)
        view.warnings.extend(f"{path.stem}: {w}" for w in child.warnings)


def mounted(view, obj, w, h):
    result = []
    for i, child in enumerate(view.mounts.get(obj, ())):
        root_id = child.root["m_GameObject"]["fileID"]
        if child.objects[root_id].get("m_IsActive", 1):
            result.append(
                (f"[mount:{i}]", for_frame(child, w, h) if child.overrides else child)
            )
    return result
