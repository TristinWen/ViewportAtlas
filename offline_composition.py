"""Mount independent, read-only prefab instances into an offline scene."""

from offline_overrides import for_frame
from offline_layout import HORIZONTAL, VERTICAL


def compose_tree(view, specs, depth=0, budget=None):
    if budget is None:
        budget = [500, 50000]
    if not isinstance(specs, list) or (specs and depth >= 16):
        raise ValueError("composition requires arrays with depth up to 16")
    for spec in specs:
        if not isinstance(spec, dict) or spec.keys() - {
            "key",
            "mount",
            "prefab",
            "children",
            "layouts",
            "fitHeight",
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
        child.item_key = spec.get("key")
        if "key" in spec:
            if type(child.item_key) not in (int, str) or not str(child.item_key):
                raise ValueError("Expected non-empty item key")
            if any(other.item_key == child.item_key for other in view.mounts[target]):
                raise ValueError(
                    f"Duplicate item key at {spec['mount']}: {child.item_key}"
                )
        budget[1] -= len(child.rects)
        if budget[1] < 0:
            raise ValueError("Composition exceeds node budget")
        fields = spec.get("nodes", {})
        if not isinstance(fields, dict):
            raise ValueError("nodes must be an object")
        child.configure(
            dict(
                layouts=spec.get("layouts", {}),
                nodes=fields,
                overrides=spec.get("overrides", []),
            )
        )
        child.fit_height = None
        if "fitHeight" in spec:
            fit = spec["fitHeight"]
            if (
                not isinstance(fit, dict)
                or fit.keys() - {"from", "inset", "min"}
                or not isinstance(fit.get("from"), str)
            ):
                raise ValueError("Invalid fitHeight")
            source = child.locate(fit["from"])
            if source not in child.groups:
                raise ValueError("fitHeight requires a layout group")
            for field in ("inset", "min"):
                x = fit.get(field, 0)
                if type(x) not in (float, int) or not 0 <= x <= 100000:
                    raise ValueError("Invalid fitHeight " + field)
            child.fit_height = (source, fit.get("inset", 0), fit.get("min"))
        compose_tree(child, spec.get("children", []), depth + 1, budget)
        view.mounts[target].append(child)
        view.warnings.extend(f"{path.stem}: {w}" for w in child.warnings)


def set_layout(self, obj, layout):
    if (
        not isinstance(layout, dict)
        or layout.get("axis") not in ("vertical", "horizontal")
        or layout.keys() - {"axis", "spacing"}
    ):
        raise ValueError("Expected repeater layout axis and optional spacing")
    vertical = layout["axis"] == "vertical"
    spacing = layout.get("spacing", 0)
    if type(spacing) not in (int, float) or not -16384 <= spacing <= 16384:
        raise ValueError("Invalid layout spacing")
    self.groups[obj] = dict(
        m_Script=dict(guid=VERTICAL if vertical else HORIZONTAL),
        m_Spacing=spacing,
        m_ChildControlWidth=0,
        m_ChildControlHeight=0,
        m_ChildForceExpandWidth=0,
        m_ChildForceExpandHeight=0,
        m_ChildAlignment=1 if vertical else 3,
    )
    self.fitters[obj] = {"m_VerticalFit" if vertical else "m_HorizontalFit": 2}


def prepare(view, w, h, frames, device=None):
    """Resolve per-screen inputs. Heights wait until horizontal allocation."""
    for host, children in view.mounts.items():
        instances = frames[id(view), host] = []
        for i, child in enumerate(children):
            obj = child.root["m_GameObject"]["fileID"]
            if not child.objects[obj].get("m_IsActive", 1):
                continue
            frame = for_frame(child, w, h, device)
            prepare(frame, w, h, frames, device)
            instances.append((f"[mount:{i}]", frame))
