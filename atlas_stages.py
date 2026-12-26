"""Opt-in authored, bound, layout, visibility and evidence projections."""


def start_layout(rect, parent, scale, overrides, bounds):
    authored = dict(rect)
    for event in reversed(overrides):
        for field, value in event.get("before", {}).items():
            if value is None:
                authored.pop(field, None)
            else:
                authored[field] = value
    return [
        dict(stage="authored", rect=bounds(parent, authored, scale)),
        dict(stage="bound", rect=bounds(parent, rect, scale)),
    ]


def explain(history, layout):
    previous = None
    for record in history:
        if previous is not None:
            record["delta"] = [
                after - before for before, after in zip(previous, record["rect"])
            ]
        previous = record["rect"]
    return dict(
        steps=history,
        space="bottom-left px",
        local=list(layout.local),
        world=list(layout.pixels),
        transformDelta=[
            world - local for local, world in zip(layout.local, layout.pixels)
        ],
    )


def control_kind(component):
    if "m_TextComponent" in component:
        return "input"
    if "m_IsOn" in component:
        return "toggle"
    if "m_FillRect" in component:
        return "slider"
    if "m_HandleRect" in component:
        return "scrollbar"
    if "m_Options" in component:
        return "dropdown"
    return "button"


def finish_scene(nodes, scene, trace):
    if not nodes:
        return
    for node in nodes:
        if trace and node.get("graphic") == "text":
            metrics = node.get("tmp", {})
            node["trace"]["textMeasure"] = {
                k: metrics[k]
                for k in ("lines", "fontPixels", "excess", "overflowFlag")
                if k in metrics
            }
