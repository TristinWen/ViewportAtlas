"""Opt-in authored, bound, layout, visibility and evidence projections."""

from dataclasses import dataclass, fields
from types import MappingProxyType


def _freeze(value):
    if isinstance(value, dict):
        return MappingProxyType({k: _freeze(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(map(_freeze, value))
    return value


def _plain(value):
    if isinstance(value, MappingProxyType):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, tuple):
        return list(map(_plain, value))
    return value


@dataclass(frozen=True)
class NodeStages:
    """A frozen view of a single node across a run, built only on request."""

    source: object
    bound: object
    layout: object
    visible: object
    evidence: object

    @classmethod
    def collect(cls, node, issues=None):
        def subset(keys):
            return {k: node[k] for k in keys if k in node}

        trace = node.get("trace", {})
        causes = trace.get("causes", {})
        steps = causes.get("steps", ())
        if len(steps) < 2:
            raise ValueError("Run verify --trace to inspect layout stages")
        source = dict(
            **subset(("sourceId", "fileID", "path")),
            rect=steps[0]["rect"],
            origin=causes["space"],
        )
        bound = dict(
            **subset(
                (
                    "textHash",
                    "sourceHash",
                    "itemKey",
                    "requestedFontSize",
                    "controlKind",
                )
            ),
            rect=steps[1]["rect"],
            rules=trace.get("rules", []),
            overrides=trace.get("overrides", []),
        )
        layout = dict(
            **subset(("rect", "layout", "canvasScale")),
            causes=causes,
            allocations=trace.get("allocations", {}),
            text=trace.get("textMeasure"),
            anchors=trace.get("anchors"),
        )
        visible = subset(
            (
                "drawn",
                "visibleRect",
                "drawOrder",
                "alpha",
                "clip",
                "graphic",
                "interactive",
                "access",
            )
        )
        evidence = dict(
            status="unverified" if issues is None else "checked", issues=issues or []
        )
        return cls(*map(_freeze, (source, bound, layout, visible, evidence)))

    def export(self):
        return {field.name: _plain(getattr(self, field.name)) for field in fields(self)}


def inspect_stages(output, args, state, root):
    from atlas_focus import inspect_nodes, read, encode
    from copy import copy
    from collections import defaultdict

    if args.fields:
        raise ValueError("Choose --stages or --fields")
    query = copy(args)
    query.budget = None
    result = inspect_nodes(output, query, state, root)
    checked = (
        not state.get("stale")
        and bool(state.get("runId"))
        and read(output / "review-run.json", {}).get("runId") == state.get("runId")
        and (output / "issues.json").is_file()
    )
    evidence = defaultdict(list)
    if checked:
        for issue in read(output / "issues.json"):
            if (issue["case"], issue["size"]) != (args.case, args.size):
                continue
            evidence[issue["path"], str(issue.get("fileID"))].append(
                {
                    k: issue[k]
                    for k in (
                        "kind",
                        "priority",
                        "pixels",
                        "basis",
                        "groupId",
                        "riskReason",
                    )
                    if k in issue
                }
            )
    projected = []
    for node in result["nodes"]:
        issues = evidence[node["path"], str(node["fileID"])] if checked else None
        projected.append(
            dict(
                nodeId=node["nodeId"], stages=NodeStages.collect(node, issues).export()
            )
        )
    result["nodes"] = projected
    if args.budget is not None:
        if not 96 <= args.budget <= 100000:
            raise ValueError("Expected budget 96..100000")
        while len(encode(result).encode()) > args.budget:
            if not projected:
                result["budgetExceeded"] = True
                break
            projected.pop()
            result["remaining"] += 1
            result["next"] = args.offset + len(projected)
            if not projected:
                result["requiresLargerBudget"] = True
    return result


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


def _subtract(rect, box):
    x, y, w, h = rect
    a, b, c, d = box
    l, t, r, end = max(x, a), max(y, b), min(x + w, a + c), min(y + h, b + d)
    if l >= r or t >= end:
        return [rect]
    return [
        part
        for part in (
            (x, y, w, t - y),
            (x, end, w, y + h - end),
            (x, t, l - x, end - t),
            (r, t, x + w - r, end - t),
        )
        if min(part[2:]) > 0
    ]


def control_access(node, boxes, kinds):
    """Subtract occlusions as a union. Distinguish visible area from clickability."""
    base = node.get("visibleRect", node["rect"])
    fragments = [base] if min(base[2:]) > 0 else []
    affected = []
    for box, kind in zip(boxes, kinds):
        rest = [piece for rect in fragments for piece in _subtract(rect, box)]
        if rest != fragments:
            affected.append(kind)
        fragments = rest
    area = sum(p[2] * p[3] for p in fragments)
    original = max(0, node["rect"][2]) * max(0, node["rect"][3])
    return dict(
        kind=node["controlKind"],
        status="hidden" if not area else "partial" if area < original else "visible",
        uncoveredPixels=area,
        ratio=round(area / original, 5) if original else 0,
        largestRegion=max(fragments, key=lambda r: r[2] * r[3], default=None),
        blockers=list(dict.fromkeys(affected)),
        canInteract=bool(area and node.get("interactive")),
        basis="projected rectangles",
    )


def finish_scene(nodes, scene, trace):
    if not nodes:
        return
    root = nodes[0]
    boxes = root.get("occlusions", [])
    for node in nodes:
        if node.get("controlKind"):
            node["access"] = control_access(node, boxes, root.get("occlusionTypes", []))
        if trace and node.get("graphic") == "text":
            metrics = node.get("tmp", {})
            node["trace"]["textMeasure"] = {
                k: metrics[k]
                for k in ("lines", "fontPixels", "excess", "overflowFlag")
                if k in metrics
            }

    if scene:
        _scene_layers(nodes, scene)


def _scene_layers(nodes, scene):
    """Resolve declared mounts against the rendered hierarchy in final draw order."""
    if (
        not isinstance(scene, dict)
        or not isinstance(scene.get("layers", []), list)
        or len(scene.get("layers", [])) > 32
    ):
        raise ValueError("Invalid scene context")
    by_path = {n["path"]: n for n in nodes if "/[mount:" not in n["path"]}
    stack = []
    for layer in scene.get("layers", []):
        target = layer["mount"]
        matched = [
            path for path in by_path if path == target or path.endswith("/" + target)
        ]
        if len(matched) != 1:
            stack.append(dict(layer, status="unresolved"))
            continue
        prefix = matched[0] + "/[mount:" + str(layer["slot"]) + "]/"
        members = [n for n in nodes if n["path"].startswith(prefix)]
        if not members:
            stack.append(dict(layer, status="inactive"))
            continue
        for node in members:
            node["sceneLayer"] = layer["name"]
        orders = [n["drawOrder"] for n in members]
        stack.append(
            dict(
                layer,
                status="active",
                path=members[0]["path"],
                rect=members[0]["rect"],
                first=min(orders),
                last=max(orders),
                controls=sum("controlKind" in n for n in members),
            )
        )
    stack.sort(key=lambda row: row.get("first", -1))
    modal = [row for row in stack if row["status"] == "active" and row["modal"]]
    controls = []
    for node in nodes:
        if "access" not in node:
            continue
        if modal and node["drawOrder"] < modal[-1]["first"]:
            node["access"].update(canInteract=False, blockedBy=modal[-1]["path"])
        controls.append(node)
    requested = scene.get("focus")
    focused = [n for n in controls if n["path"] == requested]
    state = "unknown"
    if requested:
        state = (
            "unresolved"
            if len(focused) != 1
            else "available"
            if focused[0]["access"]["canInteract"]
            else "blocked"
        )
    nodes[0]["scene"] = dict(
        layers=stack,
        controls=len(controls),
        focus=requested,
        focusStatus=state,
        basis="explicit snapshot and projected draw order",
    )
