"""Shared layout and visibility records. Coordinates are screen pixels."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Visibility:
    participant: bool
    drawn: bool
    raycast: bool
    interactive: bool
    visible_rect: tuple

    def fields(self):
        return {
            "layoutParticipant": self.participant,
            "drawn": self.drawn,
            "raycast": self.raycast,
            "interactive": self.interactive,
            "visibleRect": list(self.visible_rect),
        }


def effective_visibility(
    graphics,
    clip,
    region,
    alpha,
    participant,
    can_draw,
    accepts_input,
    allows_hits,
    control,
):
    """Keep logically visible offscreen controls eligible for bounds checks."""
    x, y, width, height = region
    l, t, r, b = clip
    left, top = max(x, l), max(y, t)
    shown = [
        g
        for g in graphics
        if g.get("_visible", True)
        and g.get("_tint", {}).get("a", 1) > 0
        and (g.get("_material") or g.get("m_Color", {}).get("a", 1) > 0)
    ]
    drawn = bool(alpha > 0 and can_draw and shown)
    raycast = bool(allows_hits and any(g.get("m_RaycastTarget", 1) for g in shown))
    interactive = bool(
        control and not control.get("_disabled") and raycast and accepts_input and drawn
    )
    return Visibility(
        participant,
        drawn,
        raycast,
        interactive,
        (
            left,
            top,
            max(0, min(r, x + width) - left) if drawn else 0,
            max(0, min(b, y + height) - top) if drawn else 0,
        ),
    )


@dataclass(frozen=True)
class Layout:
    logical: tuple
    local: tuple
    matrix: tuple
    corners: tuple
    pixels: tuple

    @classmethod
    def resolve(cls, parent_matrix, rect, box, height):
        from offline_transform import compose

        x, bottom, w, h = box
        y = height - bottom - h
        matrix = compose(parent_matrix, rect, x, y, w, h)
        a, b, c, d, e, f = matrix
        corners = tuple(
            (a * i + b * j + c, d * i + e * j + f)
            for i, j in ((x, y), (x + w, y), (x + w, y + h), (x, y + h))
        )
        xx, yy = zip(*corners)
        left, top = round(min(xx)), round(min(yy))
        pixels = (left, top, round(max(xx)) - left, round(max(yy)) - top)
        local = (round(x), round(y), round(x + w) - round(x), round(y + h) - round(y))
        return cls(
            tuple(box), local, matrix, corners, pixels if min(w, h) >= 0 else local
        )

    def trace(self, rect, parent, assigned, screen):
        return dict(
            logicalRect=self.logical,
            localPixels=self.local,
            worldCorners=self.corners,
            matrix=self.matrix,
            parentRect=tuple(parent),
            assigned=assigned,
            anchors=[rect["m_AnchorMin"], rect["m_AnchorMax"]],
            pivot=rect["m_Pivot"],
            normalizedCorners=[[x / screen[0], y / screen[1]] for x, y in self.corners],
            origin="logical:bottom-left, pixels:top-left",
        )


def measure_only(label, size, scale, font, warnings, path, node, height, width=None):
    from offline_text import layout_text

    margin = label.get("m_margin", {})
    l, t, r, b = (round(scale * margin.get(k, 0)) for k in "xyzw")
    w, h = size[0] - l - r, size[1] - t - b
    if min(w, h) > 0:
        layout_text(
            label,
            w,
            h,
            scale,
            font,
            warnings,
            path,
            node,
            height - scale * (margin.get("y", 0) + margin.get("w", 0)),
            None
            if width is None
            else width - scale * (margin.get("x", 0) + margin.get("z", 0)),
        )


def sorting_layers(project, index):
    """Resolve sorting IDs by authoring order, never by the serialized ID number."""
    path = project / "ProjectSettings/TagManager.asset"
    if not path.is_file() or not path.resolve().is_relative_to(project):
        return {0: 0}
    index.dependencies.add(path)
    layers = {}
    active = False
    for line in path.read_text("utf-8-sig", errors="replace").splitlines():
        if line.lstrip().startswith("m_SortingLayers:"):
            active = True
        elif active and line.startswith("  m_"):
            break
        elif active and line.strip().startswith("uniqueID:"):
            key = line.split(":", 1)[1].strip()
            if key.lstrip("-").isdigit():
                layers[int(key) & 0xFFFFFFFF] = len(layers)
    layers.setdefault(0, 0)
    return layers
