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
    return max(0, box[2] - box[0]) * max(0, box[3] - box[1])


def visible(node, screen):
    if node.get("hidden") or node.get("drawn") is False:
        return (0, 0, 0, 0)
    return intersection(
        intersection(edges(node["rect"]), node.get("clip", screen)), screen
    )


def loss(node, box, source, axes=(False, False)):
    left, top, right, bottom = edges(node["rect"])
    dx, dy = axes
    sides = {
        name: value
        for name, value in (
            ("left", 0 if dx else box[0] - left),
            ("right", 0 if dx else right - box[2]),
            ("top", 0 if dy else box[1] - top),
            ("bottom", 0 if dy else bottom - box[3]),
        )
        if value > 0
    }
    full = area(edges(node["rect"]))
    remainder = area(intersection(edges(node["rect"]), box))
    return dict(
        source=source,
        sides=sides,
        visibleRatio=round(remainder / max(full, 1), 4),
        pixels=max(sides.values(), default=0),
    )


class Neighbors:
    """Uniform grid; use a linear fallback for arbitrarily large rectangles."""

    def __init__(self):
        self.cells = defaultdict(list)
        self.entries = []
        self.large = []

    def peers(self, box, item, padding=0):
        left, top, right, bottom = box
        x0, y0 = floor((left - padding) / 96), floor((top - padding) / 96)
        x1, y1 = floor((right + padding) / 96), floor((bottom + padding) / 96)
        index = len(self.entries)
        if (x1 - x0 + 1) * (y1 - y0 + 1) > 256:
            self.large.append(index)
            found = range(index)
        else:
            candidates = set(self.large)
            for x in range(x0, x1 + 1):
                for y in range(y0, y1 + 1):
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
        if kind not in (
            "visible",
            "contained",
            "noOverlap",
            "align",
            "order",
            "minMargin",
        ):
            raise ValueError("Invalid assertion kind")
        paths = [n for n in nodes if fnmatchcase(n["path"], rule["path"])]
        peers = (
            [n for n in nodes if fnmatchcase(n["path"], rule["other"])]
            if "other" in rule
            else [None]
        )
        if not paths or not peers:
            absent = rule["path"] if not paths else rule["other"]
            yield dict(
                kind="assertion",
                path=absent,
                fileID=None,
                rect=[0, 0, 0, 0],
                assertion=rule.get("id", str(i)),
                relation=kind,
                expected="present",
                actual="missing",
            )
            continue
        for n in paths:
            a = edges(n["rect"])
            for peer in peers:
                if n is peer:
                    continue
                b = edges(peer["rect"]) if peer else screen
                tolerance = rule.get("tolerance", options.get("tolerance", 2))
                margins = dict(
                    zip(
                        ("left", "top", "right", "bottom"),
                        (a[0] - b[0], a[1] - b[1], b[2] - a[2], b[3] - a[3]),
                    )
                )
                if kind == "visible":
                    expected = rule.get("value", 1)
                    actual = round(area(visible(n, screen)) / max(area(a), 1), 4)
                    failed = actual < expected
                elif kind == "noOverlap":
                    expected = rule.get("value", 0)
                    actual = area(
                        intersection(
                            visible(n, screen),
                            visible(peer, screen) if peer else screen,
                        )
                    )
                    failed = actual > expected
                elif kind in ("contained", "minMargin"):
                    expected = rule.get("value", 0)
                    actual = (
                        margins[rule["edge"]]
                        if "edge" in rule
                        else min(margins.values())
                    )
                    failed = actual < expected - tolerance
                elif kind == "order":
                    axis = {"x": 0, "y": 1}[rule.get("axis", "x")]
                    expected = rule.get("value", 0)
                    actual = b[axis] - a[axis + 2]
                    failed = actual < expected - tolerance
                else:
                    edge = rule.get("edge", "left")
                    expected = rule.get("value", 0)
                    actual = dict(
                        margins,
                        centerX=(a[0] + a[2] - b[0] - b[2]) / 2,
                        centerY=(a[1] + a[3] - b[1] - b[3]) / 2,
                    )[edge]
                    failed = abs(actual - expected) > tolerance
                if failed:
                    yield dict(
                        kind="assertion",
                        path=n["path"],
                        fileID=n["fileID"],
                        rect=n["rect"],
                        assertion=rule.get("id", str(i)),
                        relation=kind,
                        interactive=bool(n.get("interactive")),
                        expected=expected,
                        actual=actual,
                        **(
                            dict(other=peer["path"], otherID=peer["fileID"])
                            if peer
                            else {}
                        ),
                    )


def _coverage(node, overlap):
    """Sample opacity at actual intersection points when layer data is present."""
    grid = node.get("alphaGrid")
    if not grid or len(grid) != 64:
        if "alphaCoverage" in node:
            return node["alphaCoverage"], "layer-average"
        return node.get("alpha", 1), "rect-alpha"
    x, y, w, h = node.get("alphaRect", node["rect"])
    l, t, r, b = overlap
    sampled = 0
    for u in range(8):
        for v in range(8):
            cx, cy = l + (u + 0.5) * (r - l) / 8, t + (v + 0.5) * (b - t) / 8
            if x <= cx < x + w and y <= cy < y + h:
                sampled += grid[
                    min(7, int((cx - x) * 8 / w)) + 8 * min(7, int((cy - y) * 8 / h))
                ]
    return sampled / (64 * 255), "layer-alpha"


def interaction(nodes, screen, options):
    touch = options.get("minTouch", 0)
    spacing = options.get("minSpacing", 0)
    check_events = options.get("checkEvents", False)
    index = Neighbors()
    for n in sorted(nodes, key=lambda item: item.get("drawOrder", 0)):
        if not n.get("graphic") or any(
            fnmatchcase(n["path"], p) for p in options.get("ignore", [])
        ):
            continue
        box = visible(n, screen)
        active = n.get("interactive")
        if check_events and n.get("raycast") and not area(box):
            box = intersection(
                intersection(edges(n["rect"]), screen), n.get("clip", screen)
            )
        if not area(box):
            continue
        if active and touch:
            extent = min(box[2] - box[0], box[3] - box[1])
            if extent < touch:
                yield dict(
                    kind="touch-size",
                    path=n["path"],
                    fileID=n["fileID"],
                    rect=n["rect"],
                    interactive=True,
                    expected=touch,
                    actual=extent,
                )
        for other, old in index.peers(box, (n, box), spacing):
            if not other.get("interactive") and other["graphic"] != "text":
                continue
            if n["path"].startswith(other["path"] + "/") or other["path"].startswith(
                n["path"] + "/"
            ):
                continue
            common = intersection(box, old)
            if not area(common):
                if spacing and active and other.get("interactive"):
                    gap = hypot(
                        max(0, common[0] - common[2]), max(0, common[1] - common[3])
                    )
                    if gap < spacing:
                        yield dict(
                            kind="touch-spacing",
                            path=n["path"],
                            fileID=n["fileID"],
                            rect=n["rect"],
                            interactive=True,
                            expected=spacing,
                            actual=round(gap, 2),
                            other=other["path"],
                            otherID=other["fileID"],
                        )
                continue
            fraction = area(common) / area(old)
            kind = None
            basis = "raycast"
            if (
                check_events
                and other.get("interactive")
                and n.get("raycast")
                and not active
            ):
                kind = "event-interception"
            elif (
                options.get("checkOcclusion", True)
                and n["graphic"] == "image"
                and other["graphic"] == "text"
                and "drawOrder" in n
                and n["drawOrder"] > other.get("drawOrder", 0)
            ):
                if n.get("hidden") or n.get("drawn") is False or other.get("hidden"):
                    continue
                ink = other.get("inkRect", other["rect"])
                if not ink:
                    continue
                text_box = intersection(edges(ink), old)
                common = intersection(common, text_box)
                if not area(common):
                    continue
                alpha, basis = _coverage(n, common)
                fraction = area(common) / area(text_box) * alpha
                if fraction >= options.get("occlusionRatio", 0.5):
                    kind = "text-obscured"
            if kind:
                yield dict(
                    kind=kind,
                    path=other["path"],
                    fileID=other["fileID"],
                    rect=other["rect"],
                    interactive=bool(other.get("interactive")),
                    other=n["path"],
                    otherID=n["fileID"],
                    fraction=round(fraction, 3),
                    coverageMethod=basis,
                    sampledPixels=64 if basis == "layer-alpha" else 0,
                    overlapRect=[
                        common[0],
                        common[1],
                        common[2] - common[0],
                        common[3] - common[1],
                    ],
                )


def locale_options(options, locale):
    fonts = options.get("localeFonts", {})
    lookup = {k.replace("_", "-").lower(): v for k, v in fonts.items()}
    language = str(locale or "").replace("_", "-").lower()
    result = dict(options)
    for key in dict.fromkeys(("*", language.split("-")[0], language)):
        overrides = lookup.get(key, {})
        if set(overrides) - {"minFont", "minFontRatio", "minWidthScale"}:
            raise ValueError("Only font thresholds can be assigned per locale")
        result.update(overrides)
    for field in ("minFont", "minFontRatio", "minWidthScale"):
        value = result.get(field, 0)
        if type(value) not in (float, int) or not 0 <= value <= (
            4096 if field == "minFont" else 1
        ):
            raise ValueError("Invalid font threshold: " + field)
    return result


def font_metrics(n, options):
    tmp = n.get("tmp") or {}
    actual = tmp.get("fontSize") or n.get("fontSize")
    target = tmp.get("requestedFontSize") or n.get("requestedFontSize")
    minimum = max(
        options.get("minFont", 0), (target or 0) * options.get("minFontRatio", 0)
    )
    ratio = actual / target if actual and target else None
    first = tmp.get("firstLostCluster")
    if first is None:
        first = next(
            (r["start"] for r in tmp.get("fontRuns", []) if r.get("missing")), None
        )
    return dict(
        fontSize=actual,
        requested=target,
        minimum=round(minimum, 3),
        ratio=round(ratio, 3) if ratio is not None else None,
        widthScale=tmp.get("widthScale", 1),
        firstMissingCluster=first,
        reason=tmp.get("sizeReason")
        or ("auto-size" if ratio is not None and ratio < 1 else "configured size"),
    )


def font_issues(n, options):
    tmp = n.get("tmp") or {}
    metrics = font_metrics(n, options)
    base = dict(path=n["path"], fileID=n["fileID"], rect=n["rect"], **metrics)
    actual = metrics["fontSize"]
    if actual and actual < metrics["minimum"]:
        yield dict(base, kind="small-text", expected=metrics["minimum"], actual=actual)
    if metrics["widthScale"] < options.get("minWidthScale", 0):
        yield dict(
            base,
            kind="compressed-text",
            expected=options["minWidthScale"],
            actual=metrics["widthScale"],
        )
    missing = (
        tmp.get("missingGlyphs")
        or tmp.get("firstMissing")
        or n.get("firstMissing")
        or n.get("missingGlyphs")
    )
    if missing:
        yield dict(
            base,
            kind="missing-glyph",
            actual=missing[0] if isinstance(missing, list) else missing,
            expected="glyph",
        )
    if tmp.get("truncated") and not tmp.get("overflowFlag"):
        yield dict(
            base,
            kind="text-truncated",
            actual=tmp.get("firstLostCluster"),
            expected="all clusters",
        )


def _failure_step(node, screen, sides, tolerance):
    trace = node.get("trace", {}).get("causes", {})
    for step in trace.get("steps", []):
        if not step.get("rect"):
            continue
        x, y, w, h = step["rect"]
        screen_rect = [x, screen[3] - y - h, w, h]
        exceed = loss(dict(rect=screen_rect), screen, "screen")
        if any(exceed["sides"].get(d, 0) > tolerance for d in sides):
            return dict(
                stage=step["stage"],
                rect=screen_rect,
                delta=step.get("delta"),
                deltaSpace=trace.get("space", "bottom-left px"),
            )
    if any(trace.get("transformDelta", [])):
        return dict(
            stage="transform",
            rect=node["rect"],
            delta=trace["transformDelta"],
            deltaSpace="top-left px",
        )
    return dict(stage="resolved-geometry", rect=node["rect"])


def trace_ancestors(items, nodes, screen, tolerance):
    """Walk evaluated geometry, including non-graphic containers absent from alerts."""
    for item in items:
        path = item["path"]
        if path in nodes:
            node = nodes[path]
            if node.get("controlKind"):
                item["controlKind"] = node["controlKind"]
            if node.get("graphic"):
                item["graphic"] = node["graphic"]
        sides = item.get("sides", {})
        if not sides or item.get("source") != "screen":
            continue
        chain = []
        parts = path.split("/")
        for end in range(1, len(parts) + 1):
            link = "/".join(parts[:end])
            n = nodes.get(link)
            if not n or n.get("hidden") or min(n["rect"][2:]) <= 0:
                continue
            extent = loss(n, screen, "screen", n.get("scrollAxes", (False, False)))
            overlap = {
                d: v for d, v in extent["sides"].items() if d in sides and v > tolerance
            }
            if overlap:
                chain.append(
                    dict(
                        path=link,
                        fileID=n["fileID"],
                        sides=overlap,
                        **_failure_step(n, screen, overlap, tolerance),
                    )
                )
        if chain:
            item["constraintChain"] = chain
            item["firstFailure"] = chain[0]


def causes(items):
    paths = {item["path"] for item in items}
    affected = defaultdict(set)
    for item in items:
        parts = item["path"].split("/")
        ancestors = ("/".join(parts[:i]) for i in range(1, len(parts)))
        cause = item.get("firstFailure", {}).get("path")
        root = next((p for p in ancestors if p in paths or p == cause), item["path"])
        item["firstAffectedAncestor"] = root
        if root != item["path"]:
            affected[root].add(item["path"])
    for item in items:
        item["affectedDescendants"] = len(affected[item["firstAffectedAncestor"]])


class Exemptions:
    """Validate all records up front, including expired and never-matched entries."""

    def __init__(self, options, today=None):
        self.today = today or date.today()
        self.rules = []
        self.by_key = defaultdict(list)
        self.scope = set()
        for i, rule in enumerate(options.get("exemptions", [])):
            required = ("kind", "path", "case", "reason", "expires")
            if not isinstance(rule, dict) or not all(
                isinstance(rule.get(k), str) and rule[k].strip() for k in required
            ):
                raise ValueError(
                    "Exemptions require kind, path, case, reason and expires"
                )
            if (
                set(rule)
                - set(required)
                - {
                    "id",
                    "size",
                    "state",
                    "locale",
                    "host",
                    "projectId",
                    "fileID",
                    "other",
                    "assertion",
                    "node",
                }
            ):
                raise ValueError("Unknown exemption constraint")
            until = date.fromisoformat(rule["expires"])
            days = (until - self.today).days
            entry = dict(
                rule=rule,
                id=rule.get("id", str(i)),
                remainingDays=days,
                hits=0,
                matched=0,
            )
            self.rules.append(entry)
            self.by_key[(rule["case"], rule["path"], rule["kind"])].append(entry)

    def observe(self, row, size):
        for entry in self.rules:
            rule = entry["rule"]
            if (
                rule["case"] == row["case"]
                and rule.get("size", size) == size
                and all(
                    rule.get(k, row.get(k)) == row.get(k)
                    for k in ("locale", "state", "host", "projectId")
                )
            ):
                self.scope.add(entry["id"])

    def match(self, item, row=None):
        for entry in self.by_key.get((item["case"], item["path"], item["kind"]), ()):
            rule = entry["rule"]
            if any(
                rule[k] != item.get(k, (row or {}).get(k))
                for k in (
                    "size",
                    "state",
                    "locale",
                    "host",
                    "projectId",
                    "fileID",
                    "other",
                    "assertion",
                    "node",
                )
                if k in rule
            ):
                continue
            entry["matched"] += 1
            if entry["remainingDays"] >= 0:
                entry["hits"] += 1
                return dict(
                    reason=rule["reason"],
                    expires=rule["expires"],
                    exemptionId=entry["id"],
                )
        return None

    def report(self):
        counts = defaultdict(int)
        for entry in self.rules:
            status = (
                "expired"
                if entry["remainingDays"] < 0
                else "out-of-scope"
                if entry["id"] not in self.scope
                else "unused"
                if not entry["hits"]
                else "expiring"
                if entry["remainingDays"] <= 7
                else "active"
            )
            entry["status"] = status
            counts[status] += 1
        return dict(day=self.today.isoformat(), counts=dict(counts), rules=self.rules)


def waiver(item, options, today=None):
    return Exemptions(options, today).match(item)
