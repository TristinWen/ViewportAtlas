"""Explicit layout assertions and screen-space evidence. All units are pixels."""
from collections import defaultdict
from datetime import date
from fnmatch import fnmatchcase
from math import floor, hypot


def edges(rect):
    x, y, a, b = rect
    return x, y, x + a, y + b


def intersection(a, b):
    return max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])


def area(box):
    return max(0, box[2]-box[0]) * max(0, box[3]-box[1])


def visible(node, screen):
    if node.get("hidden") or node.get("drawn") is False:
        return (0, 0, 0, 0)
    return intersection(intersection(edges(node["rect"]), node.get("clip", screen)), screen)


def loss(node, box, source, axes=(False, False)):
    left, top, right, bottom = edges(node["rect"])
    dx, dy = axes
    sides = {name: value for name, value in (
        ("left", 0 if dx else box[0]-left), ("right", 0 if dx else right-box[2]),
        ("top", 0 if dy else box[1]-top), ("bottom", 0 if dy else bottom-box[3])
    ) if value > 0}
    full = area(edges(node["rect"]))
    remainder = area(intersection(edges(node["rect"]), box))
    return dict(source=source, sides=sides, visibleRatio=round(remainder/max(full, 1), 4),
                pixels=max(sides.values(), default=0))


class Neighbors:
    """Uniform grid; use a linear fallback for arbitrarily large rectangles."""
    def __init__(self):
        self.cells = defaultdict(list)
        self.entries = []
        self.large = []

    def peers(self, box, item, padding=0):
        left, top, right, bottom = box
        x0, y0 = floor((left-padding)/96), floor((top-padding)/96)
        x1, y1 = floor((right+padding)/96), floor((bottom+padding)/96)
        index = len(self.entries)
        if (x1-x0+1) * (y1-y0+1) > 256:
            self.large.append(index)
            found = range(index)
        else:
            candidates = set(self.large)
            for x in range(x0, x1+1):
                for y in range(y0, y1+1):
                    cell = self.cells[x, y]
                    candidates.update(cell)
                    cell.append(index)
            found = sorted(candidates)
        self.entries.append(item)
        return (self.entries[i] for i in found)


def assertion_issues(nodes, options, width, height):
    screen = (0, 0, width, height)
    for i, rule in enumerate(options.get("assertions", [])):
        kind = rule["kind"]
        if kind not in ("visible", "contained", "noOverlap", "align", "order", "minMargin"):
            raise ValueError("Invalid assertion kind")
        paths = [n for n in nodes if fnmatchcase(n["path"], rule["path"])]
        peers = ([n for n in nodes if fnmatchcase(n["path"], rule["other"])]
                 if "other" in rule else [None])
        if not paths or not peers:
            absent = rule["path"] if not paths else rule["other"]
            yield dict(kind="assertion", path=absent, fileID=None, rect=[0,0,0,0],
                       assertion=rule.get("id", str(i)), relation=kind, expected="present", actual="missing")
            continue
        for n in paths:
            a = edges(n["rect"])
            for peer in peers:
                if n is peer:
                    continue
                b = edges(peer["rect"]) if peer else screen
                tolerance = rule.get("tolerance", options.get("tolerance", 2))
                margins = dict(zip(("left", "top", "right", "bottom"),
                                   (a[0]-b[0], a[1]-b[1], b[2]-a[2], b[3]-a[3])))
                if kind == "visible":
                    expected = rule.get("value", 1)
                    actual = round(area(visible(n, screen)) / max(area(a), 1), 4)
                    failed = actual < expected
                elif kind == "noOverlap":
                    expected = rule.get("value", 0)
                    actual = area(intersection(visible(n, screen), visible(peer, screen) if peer else screen))
                    failed = actual > expected
                elif kind in ("contained", "minMargin"):
                    expected = rule.get("value", 0)
                    actual = margins[rule["edge"]] if "edge" in rule else min(margins.values())
                    failed = actual < expected - tolerance
                elif kind == "order":
                    axis = {"x": 0, "y": 1}[rule.get("axis", "x")]
                    expected = rule.get("value", 0)
                    actual = b[axis] - a[axis+2]
                    failed = actual < expected - tolerance
                else:
                    edge = rule.get("edge", "left")
                    expected = rule.get("value", 0)
                    actual = dict(margins, centerX=(a[0]+a[2]-b[0]-b[2])/2,
                                  centerY=(a[1]+a[3]-b[1]-b[3])/2)[edge]
                    failed = abs(actual-expected) > tolerance
                if failed:
                    yield dict(kind="assertion", path=n["path"], fileID=n["fileID"], rect=n["rect"],
                               assertion=rule.get("id", str(i)), relation=kind,
                               interactive=bool(n.get("interactive")), expected=expected, actual=actual,
                               **(dict(other=peer["path"], otherID=peer["fileID"]) if peer else {}))


def _coverage(node, overlap):
    """Sample opacity at actual intersection points when layer data is present."""
    grid = node.get("alphaGrid")
    if not grid or len(grid) != 64:
        if "alphaCoverage" in node:
            return node["alphaCoverage"], "layer-average"
        return node.get("alpha", 1), "rect-alpha"
    x, y, w, h = node["rect"]
    l, t, r, b = overlap
    indices = [min(7,max(0,int((l+(u+0.5)*(r-l)/8-x)*8/w))) +
               8*min(7,max(0,int((t+(v+0.5)*(b-t)/8-y)*8/h))) for u in range(8) for v in range(8)]
    return sum(grid[i] for i in indices) / (64*255), "layer-alpha"


def interaction(nodes, screen, options):
    touch = options.get("minTouch", 0)
    spacing = options.get("minSpacing", 0)
    check_events = options.get("checkEvents", False)
    index = Neighbors()
    for n in sorted(nodes, key=lambda item: item.get("drawOrder", 0)):
        if not n.get("graphic") or any(fnmatchcase(n["path"], p) for p in options.get("ignore", [])):
            continue
        box = visible(n, screen)
        active = n.get("interactive")
        if check_events and n.get("raycast") and not area(box):
            box = intersection(intersection(edges(n["rect"]), screen), n.get("clip", screen))
        if not area(box):
            continue
        if active and touch:
            extent = min(box[2]-box[0], box[3]-box[1])
            if extent < touch:
                yield dict(kind="touch-size", path=n["path"], fileID=n["fileID"],
                           rect=n["rect"], interactive=True, expected=touch, actual=extent)
        for other, old in index.peers(box, (n, box), spacing):
            if not other.get("interactive") and other["graphic"] != "text":
                continue
            if n["path"].startswith(other["path"]+"/") or other["path"].startswith(n["path"]+"/"):
                continue
            common = intersection(box, old)
            if not area(common):
                if spacing and active and other.get("interactive"):
                    gap = hypot(max(0, common[0]-common[2]), max(0, common[1]-common[3]))
                    if gap < spacing:
                        yield dict(kind="touch-spacing", path=n["path"], fileID=n["fileID"],
                                   rect=n["rect"], interactive=True, expected=spacing, actual=round(gap,2),
                                   other=other["path"], otherID=other["fileID"])
                continue
            fraction = area(common) / area(old)
            kind = None
            basis = "raycast"
            if check_events and other.get("interactive") and n.get("raycast") and not active:
                kind = "event-interception"
            elif (options.get("checkOcclusion", True) and n["graphic"] == "image"
                  and other["graphic"] == "text" and "drawOrder" in n
                  and n["drawOrder"] > other.get("drawOrder", 0)):
                alpha, basis = _coverage(n, common)
                fraction *= alpha
                if fraction >= options.get("occlusionRatio", 0.5):
                    kind = "text-obscured"
            if kind:
                yield dict(kind=kind, path=other["path"], fileID=other["fileID"],
                           rect=other["rect"], interactive=bool(other.get("interactive")),
                           other=n["path"], otherID=n["fileID"], fraction=round(fraction, 3),
                           coverageMethod=basis)


def font_issues(n, options):
    tmp = n.get("tmp") or {}
    actual = tmp.get("fontSize") or n.get("fontSize")
    target = tmp.get("requestedFontSize") or n.get("requestedFontSize")
    minimum = options.get("minFont", 0)
    ratio = actual / target if actual and target else None
    if actual and (actual < minimum or (ratio is not None and ratio < options.get("minFontRatio", 0))):
        yield dict(kind="small-text", path=n["path"], fileID=n["fileID"], rect=n["rect"],
                   expected=max(minimum, (target or 0)*options.get("minFontRatio", 0)),
                   actual=actual, requested=target, ratio=round(ratio, 3) if ratio else None,
                   reason="auto-size" if ratio is not None and ratio < 1 else "configured size")
    missing = tmp.get("firstMissing") or n.get("firstMissing") or n.get("missingGlyphs")
    if missing:
        yield dict(kind="missing-glyph", path=n["path"], fileID=n["fileID"], rect=n["rect"],
                   actual=missing[0] if isinstance(missing, list) else missing, expected="glyph")


def causes(items):
    paths = {item["path"] for item in items}
    affected = defaultdict(set)
    for item in items:
        parts = item["path"].split("/")
        ancestors = ("/".join(parts[:i]) for i in range(1, len(parts)))
        root = next((p for p in ancestors if p in paths), item["path"])
        item["firstAffectedAncestor"] = root
        if root != item["path"]:
            affected[root].add(item["path"])
    for item in items:
        item["affectedDescendants"] = len(affected[item["firstAffectedAncestor"]])


def waiver(item, options, today=None):
    for rule in options.get("exemptions", []):
        if not all(rule.get(k) for k in ("kind","path","case","reason","expires")):
            raise ValueError("Exemptions require kind, path, case, reason and expires")
        if (rule["kind"] == item["kind"] and rule["case"] == item["case"]
                and rule["path"] == item["path"]
                and rule.get("size", item["size"]) == item["size"]
                and date.fromisoformat(rule["expires"]) >= (today or date.today())):
            return dict(reason=rule["reason"], expires=rule["expires"])
    return None
