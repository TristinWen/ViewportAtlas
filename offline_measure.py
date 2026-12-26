"""Measure group trees horizontally, then resolve height at allocated widths."""

from offline_layout import arrange, fit_group
from offline_sprite import preferred_image
from offline_text import measure_lines, line_step


def preferred_text(
    label, rect, element, group, scale, font, warnings, path, width=None
):
    missing = [
        axis
        for axis, field in enumerate(("Width", "Height"))
        if group.get("m_ChildControl" + field, 1)
        and element.get("m_Preferred" + field, -1) < 0
        and (
            (width is None and (axis == 0 or rect["m_SizeDelta"]["y"] <= 0))
            or (width is not None and axis == 1)
        )
    ]
    if not missing:
        return element
    margin = label.get("m_margin", {})
    dx = scale * (margin.get("x", 0) + margin.get("z", 0))
    dy = scale * (margin.get("y", 0) + margin.get("w", 0))
    constraint = width
    if constraint is None:
        constraint = element.get("m_PreferredWidth", -1)
        if constraint < 0:
            constraint = rect["m_SizeDelta"]["x"]
        constraint *= scale
    natural = None
    if 0 in missing or constraint <= 0:
        _, px, lines, lengths = measure_lines(
            label, float("inf"), scale, font, warnings, path
        )
        natural = max(lengths) + dx
    if 1 in missing and constraint > 0 and (natural is None or constraint < natural):
        _, px, lines, _ = measure_lines(
            label, max(1, constraint - dx), scale, font, warnings, path
        )
    result = element.copy()
    if 0 in missing:
        result["m_PreferredWidth"] = natural / scale
    if 1 in missing:
        result["m_PreferredHeight"] = (
            dy + px + line_step(label, px) * (len(lines) - 1)
        ) / scale
    return result


class GroupMeasure:
    def __init__(self, scale, instances, warnings, reference_ppu=100):
        self.reference_ppu = reference_ppu
        self.scale = scale
        self.instances = instances
        self.warnings = warnings
        self.cache = {}
        self.stack = []
        self.fitted = {}

    def _children(self, view, obj, rect, values):
        for ref in rect.get("m_Children") or ():
            target = view.rects.get(ref["fileID"])
            if target:
                key = target["m_GameObject"]["fileID"]
                if view.objects[key].get("m_IsActive", 1):
                    yield key, view, target, values
        if obj in view.repeaters:
            row, items = view.repeaters[obj]
            for i, override in enumerate(items):
                yield str(i), row, row.root, override
        for slot, child in self.instances.get((id(view), obj), ()):
            yield slot, child, child.root, None

    def group(self, view, obj, rect, values, path, width=None):
        token = (id(view), obj, id(values), width)
        if token in self.cache:
            return self.cache[token]
        key = token[:2]
        if key in [item[0] for item in self.stack]:
            raise ValueError(
                "Cyclic layout group: "
                + " -> ".join([name for _, name in self.stack] + [path])
            )
        self.stack.append((key, path))
        try:
            result = self._measure(view, obj, rect, values, path, width)
            self.cache[token] = result
            return result
        finally:
            self.stack.pop()

    def _measure(self, view, obj, rect, values, path, width):
        scale = self.scale
        group = view.groups[obj]
        children = list(self._children(view, obj, rect, values))
        entries, pending = [], []
        for slot, child, target, bindings in children:
            key = target["m_GameObject"]["fileID"]
            element = child.elements.get(key, {})
            if element.get("m_IgnoreLayout"):
                continue
            child_path = path + "/" + str(child.objects[key]["m_Name"])
            label = child.texts.get(key)
            if label and bindings and key in bindings:
                label = dict(label, m_text=str(bindings[key]))
            if "m_CellSize" not in group:
                if label:
                    element = preferred_text(
                        label,
                        target,
                        element,
                        group,
                        scale,
                        child.font,
                        self.warnings,
                        child_path,
                    )
                elif key in child.groups:
                    _, dims = self.group(child, key, target, bindings, child_path)
                    element = self._nested(group, target, element, dims, False)
                elif child.images.get(key):
                    img = child.images[key][0]
                    asset = (bindings or {}).get(
                        key, img.get("preview_image")
                    ) or child.paths.get(img.get("m_Sprite", {}).get("guid"))
                    element = preferred_image(
                        asset,
                        img,
                        target,
                        element,
                        group,
                        self.reference_ppu,
                    )
            entries.append((slot, target, element))
            pending.append((child, key, bindings, child_path, label))
        preferred = dict(m_HorizontalFit=2, m_VerticalFit=2)
        pivot = {"x": 0, "y": 0}
        natural = fit_group(group, entries, (0, 0, 0, 0), pivot, preferred, scale)
        if width is None:
            return entries, tuple(n / scale for n in natural[2:])
        horizontal = fit_group(
            group,
            entries,
            (0, 0, width, 0),
            pivot,
            {"m_HorizontalFit": view.fitters.get(obj, {}).get("m_HorizontalFit", 0)},
            scale,
        )
        slots = arrange(group, entries, horizontal, scale)
        if "m_CellSize" not in group:
            for i, (slot, target, element) in enumerate(entries):
                child, key, bindings, child_path, label = pending[i]
                allocated = slots[slot][2]
                explicit = child.elements.get(key, {})
                if label:
                    # Replace only computed height. A serialized LayoutElement wins.
                    if explicit.get("m_PreferredHeight", -1) < 0:
                        element = preferred_text(
                            label,
                            target,
                            dict(element, m_PreferredHeight=-1),
                            group,
                            scale,
                            child.font,
                            self.warnings,
                            child_path,
                            allocated,
                        )
                elif key in child.groups:
                    _, dims = self.group(
                        child, key, target, bindings, child_path, allocated
                    )
                    element = self._nested(group, target, explicit, dims, True)
                if child is not view and getattr(child, "fit_height", None):
                    height = self.fit_height(child, child_path, allocated)
                    target = dict(
                        target, m_SizeDelta=dict(target["m_SizeDelta"], y=height)
                    )
                    element = dict(
                        element, m_PreferredHeight=height, m_MinHeight=height
                    )
                entries[i] = slot, target, element
        height = fit_group(
            group, entries, horizontal, pivot, {"m_VerticalFit": 2}, scale
        )[3]
        return entries, (natural[2] / scale, height / scale)

    @staticmethod
    def _nested(group, target, element, sizes, constrained):
        result = element.copy()
        for axis, field in enumerate(("Width", "Height")):
            prop = "m_Preferred" + field
            if (
                group.get("m_ChildControl" + field, 1)
                and (
                    target["m_SizeDelta"]["xy"[axis]] <= 0 or constrained and axis == 1
                )
                and element.get(prop, -1) < 0
            ):
                result[prop] = sizes[axis]
        return result

    def fit_height(self, frame, path, width):
        token = id(frame), width
        if token in self.fitted:
            return self.fitted[token]
        source, inset, minimum = frame.fit_height
        target = next(
            (r for r in frame.rects.values() if r["m_GameObject"]["fileID"] == source),
            None,
        )
        if target is None:
            raise ValueError(f"Missing fitHeight target at {path}: object {source}")
        # Descendants can inherit only part of the mounted root width.
        current = target
        chain = []
        labels = []
        seen = set()
        while current is not frame.root:
            key = current["m_GameObject"]["fileID"]
            labels.append(
                str(getattr(frame, "objects", {}).get(key, {}).get("m_Name", key))
            )
            if key in seen:
                raise ValueError(
                    f"Cyclic fitHeight path: {path} ({' -> '.join(labels)})"
                )
            seen.add(key)
            chain.append(current)
            parent = (current.get("m_Father") or {}).get("fileID")
            current = frame.rects.get(parent)
            if current is None:
                raise ValueError(
                    f"Missing fitHeight parent at {path} ({' -> '.join(labels)} -> {parent})"
                )
        for rect in reversed(chain):
            width = (
                width * (rect["m_AnchorMax"]["x"] - rect["m_AnchorMin"]["x"])
                + rect["m_SizeDelta"]["x"] * self.scale
            )
        _, dimensions = self.group(frame, source, target, None, path, width)
        floor = minimum if minimum is not None else frame.root["m_SizeDelta"]["y"]
        result = max(floor, dimensions[1] + inset)
        self.fitted[token] = result
        return result
