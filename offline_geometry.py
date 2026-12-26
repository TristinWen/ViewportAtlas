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
