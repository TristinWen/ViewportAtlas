"""Conservative offline layout hints. Rectangles use top-left pixel coordinates."""

from collections import Counter, defaultdict
from fnmatch import fnmatchcase
from hashlib import sha256
from pathlib import Path

from PIL import Image, ImageDraw

from atlas_suite import read
import atlas_relations as relations
import atlas_baseline as baseline
import atlas_constraints as constraints
import atlas_quality as quality
from frame_cache import key
from output_retention import retain
from project_rules import save as save  # public compatibility export
from atlas_report import save_report


def classify(item):
    kind = item["kind"]
    if item.get("interactive") and kind in ("bounds", "safe-area", "display-occlusion"):
        if item.get("visibleRatio", 1) <= 0.5 or item.get("fraction", 0) >= 0.5:
            return "high", "geometry"
    if kind == "assertion":
        return "high", "assertion"
    if item.get("critical") and kind in (
        "bounds",
        "text-overflow",
        "text-clipped",
        "safe-area",
        "offscreen",
    ):
        return "high", "geometry" if kind != "text-overflow" else "estimate"
    if kind in (
        "text-clipped",
        "text-obscured",
        "touch-size",
        "missing-glyph",
        "small-text",
        "compressed-text",
        "text-truncated",
    ):
        return "medium", "estimate"
    if kind in ("offscreen", "collapsed", "control-clipped") and item.get(
        "interactive"
    ):
        return "high", "geometry"
    if kind in (
        "bounds",
        "offscreen",
        "collapsed",
        "control-overlap",
        "text-overflow",
        "texture-unresolved",
    ):
        return "medium", "estimate" if kind in (
            "control-overlap",
            "text-overflow",
        ) else "geometry"
    return "review", "comparison" if "relation" in item else "estimate"


def likely_bleed(node, w, h):
    if not node.get("passiveLeaf") or node.get("interactive"):
        return False
    x, y, a, b = node["rect"]
    if min(a, b) <= 0 or x >= w or y >= h or x + a <= 0 or y + b <= 0:
        return False
    dx, dy = max(0, -x, x + a - w), max(0, -y, y + b - h)
    if (
        node.get("rawImage")
        and a >= w
        and b >= h
        and abs(2 * x + a - w) <= 2
        and abs(2 * y + b - h) <= 2
    ):
        return True
    fraction = 0.05 if node.get("ignoreLayout") else 0.02
    return max(dx, dy) <= 32 and dx <= fraction * a and dy <= fraction * b


def detect(frame, w, h, options):
    tolerance = options.get("tolerance", 2)
    if not isinstance(tolerance, (int, float)) or tolerance < 0:
        raise ValueError("Invalid tolerance")
    warnings = defaultdict(set)
    diagnostics = frame.get("diagnostics") or quality.diagnostics(
        frame["nodes"], frame["warnings"]
    )
    for warning in diagnostics:
        if warning.get("ambiguous"):
            continue
        code = warning.get("code")
        if code in (
            "text-overflow",
            "texture-unresolved",
            "missing-glyph",
            "mask-unresolved",
        ):
            target = warning.get("node") or warning.get("path")
            if target:
                warnings[target].add(code)
    issues = []
    groups = defaultdict(constraints.Neighbors)
    buttons = defaultdict(constraints.Neighbors)
    paths = {n["path"]: n for n in frame["nodes"]}
    screen = (0, 0, w, h)
    root = frame["nodes"][0] if frame["nodes"] else {}
    safe = constraints.edges(root["safeRect"]) if root.get("safeRect") else screen
    for n in frame["nodes"]:
        path = n["path"]
        if (
            n.get("hidden")
            or not n.get("graphic")
            or any(fnmatchcase(path, p) for p in options.get("ignore", []))
        ):
            continue
        x, y, a, b = n["rect"]

        # A recycled row wholly beyond a scrolling viewport is expected.
        sx, sy = n.get("scrollAxes", (False, False))
        l, t, r, cb = n.get("clip", (0, 0, w, h))
        if (
            not options.get("includeMasked")
            and min(a, b) > 0
            and ((sx and (x >= r or x + a <= l)) or (sy and (y >= cb or y + b <= t)))
        ):
            continue

        def add(kind, **extra):
            issues.append(
                dict(
                    kind=kind,
                    path=path,
                    fileID=n["fileID"],
                    rect=n["rect"],
                    node=n.get("_token"),
                    interactive=bool(n.get("interactive")),
                    **extra,
                )
            )

        if min(a, b) <= 0:
            add("collapsed")
            continue
        important = n.get("interactive") or n.get("graphic") == "text"
        warning_codes = warnings[path] | warnings.get(n.get("stableId"), set())
        if n["graphic"] == "text":
            for finding in constraints.font_issues(n, options):
                issues.append(finding)
                warning_codes.discard(finding["kind"])
        if important and safe != screen and not sx and not sy:
            losses = constraints.loss(n, safe, "safeArea")
            if (
                losses["pixels"] > tolerance
                and not constraints.loss(n, screen, "screen")["pixels"]
            ):
                add("safe-area", **losses)
        if important and not (sx or sy):
            for obstacle in root.get("occlusions", []):
                blocked = constraints.intersection(
                    constraints.edges(obstacle), constraints.edges(n["rect"])
                )
                if constraints.area(blocked):
                    add(
                        "display-occlusion",
                        fraction=round(constraints.area(blocked) / (a * b), 3),
                        clip=obstacle,
                    )
                    break
        parent = paths.get(path.rpartition("/")[0])
        if options.get("checkParent") and important and parent and not n.get("clip"):
            losses = constraints.loss(
                n, constraints.edges(parent["rect"]), parent["path"], (sx, sy)
            )
            if (
                losses["pixels"] > tolerance
                and not constraints.loss(n, screen, "screen")["pixels"]
            ):
                add("parent-overflow", **losses)
        if n.get("clip") and n["graphic"] == "text" and not n.get("interactive"):
            losses = constraints.loss(n, n["clip"], "clip", (sx, sy))
            if (
                losses["pixels"] > tolerance
                and not constraints.loss(n, screen, "screen")["pixels"]
            ):
                add("text-clipped", clip=n["clip"], **losses)
        tmp = n.get("tmp")
        if tmp and tmp.get("overflowFlag"):
            add(
                "text-overflow",
                excess=tmp["excess"],
                **constraints.font_metrics(n, options),
            )
        visible = (max(l, x), max(t, y), min(r, x + a), min(cb, y + b))
        if n.get("interactive"):
            losses = [
                max(0, l - x, x + a - r) if not sx else 0,
                max(0, t - y, y + b - cb) if not sy else 0,
            ]
            if (
                n.get("clip")
                and max(losses) > tolerance
                and x >= 0
                and y >= 0
                and x + a <= w
                and y + b <= h
            ):
                add(
                    "control-clipped",
                    clip=n["clip"],
                    **constraints.loss(n, n["clip"], "clip", (sx, sy)),
                )
            left, top, right, bottom = visible
            area = max(0, right - left) * max(0, bottom - top)
            if area and area < w * h * 0.65:
                peers = buttons[path.rpartition("/")[0]]
                for other, (ol, ot, orr, ob), oa in peers.peers(
                    visible, (n, visible, area)
                ):
                    dx = min(right, orr) - max(left, ol)
                    dy = min(bottom, ob) - max(top, ot)
                    if min(dx, dy) > tolerance and dx * dy >= 0.15 * min(area, oa):
                        add(
                            "control-overlap",
                            other=other["path"],
                            otherID=other["fileID"],
                            peer=other.get("_token"),
                            fraction=round(dx * dy / min(area, oa), 3),
                        )
        if n.get("sourceSize") and min(a, b) >= 16 and a * b < w * h * 0.5:
            sw, sh = n["sourceSize"]
            if min(sw, sh) >= 16 and 0.95 <= sw / sh <= 1.05:
                ratio = (a / b) / (sw / sh)
                if max(ratio, 1 / ratio) > options.get("stretchRatio", 1.25):
                    add(
                        "image-stretch",
                        sourceSize=n["sourceSize"],
                        factor=round(max(ratio, 1 / ratio), 3),
                    )
        if (
            n.get("masked")
            and not options.get("includeMasked")
            and not n.get("interactive")
        ):
            continue
        excess = max(0 if sx else max(-x, x + a - w), 0 if sy else max(-y, y + b - h))
        # A padded text box can extend past the screen without losing any ink.
        ink = n.get("inkRect")
        # A very short fragment touching a text edge may be a truncated line,
        # even if all recorded ink lies inside the display.
        font_pixels = (tmp or {}).get("fontPixels")
        clipped_fragment = (
            ink
            and font_pixels
            and n.get("graphic") == "text"
            and ink[3] < font_pixels * 0.45
            and ink[2] > font_pixels * 2
            and min(abs(ink[1] - y), abs(ink[1] + ink[3] - y - b)) <= 1
        )
        if clipped_fragment and excess > tolerance:
            add(
                "text-clipped", source="text-layer", expected=font_pixels, actual=ink[3]
            )
        ink_safe = (
            n["graphic"] == "text"
            and ink
            and not n.get("interactive")
            and constraints.area(constraints.edges(ink)) > 0
            and constraints.loss(dict(rect=ink), screen, "screen", (sx, sy))["pixels"]
            <= tolerance
            and not any(fnmatchcase(path, p) for p in options.get("critical", []))
        )
        if excess > tolerance and (
            options.get("strictBounds") or (not ink_safe and not likely_bleed(n, w, h))
        ):
            add(
                "offscreen"
                if x >= w or y >= h or x + a <= 0 or y + b <= 0
                else "bounds",
                **constraints.loss(n, screen, "screen", (sx, sy)),
            )
        if (
            tmp
            and tmp.get("widthRisk")
            and not tmp.get("overflowFlag")
            and tmp["excess"][0] > tolerance
        ):
            add(
                "text-width",
                excess=tmp["excess"],
                **constraints.font_metrics(n, options),
            )
        for kind in sorted(warning_codes):
            if kind != "text-overflow" or not tmp:
                add(kind)
        if n["graphic"] == "text":
            ink = n.get("inkRect", n["rect"])
            if not ink:
                continue
            x, y, a, b = ink
            siblings = groups[path.rpartition("/")[0]]
            for other in siblings.peers(constraints.edges(ink), n):
                l, t, c, d = other.get("inkRect", other["rect"])
                dx = min(l + c, x + a) - max(l, x)
                dy = min(t + d, y + b) - max(t, y)
                if min(dx, dy) > tolerance and dx * dy >= 0.2 * min(a * b, c * d):
                    add(
                        "text-overlap",
                        other=other["path"],
                        otherID=other["fileID"],
                        peer=other.get("_token"),
                    )
    issues.extend(constraints.assertion_issues(frame["nodes"], options, w, h))
    issues.extend(constraints.interaction(frame["nodes"], screen, options))
    constraints.trace_ancestors(issues, paths, screen, tolerance)
    for item in issues:
        if any(fnmatchcase(item["path"], p) for p in options.get("critical", [])):
            item["critical"] = True
    return issues


def _diagram(im, item):
    """Depict out-of-frame geometry without implying any offscreen pixels were captured."""
    from math import hypot

    x, y, w, h = item["rect"]
    l, t = min(0, x), min(0, y)
    r, b = max(im.width, x + w), max(im.height, y + h)
    scale = min(464 / (r - l), 270 / (b - t))
    canvas = Image.new("RGB", (512, 336), "#111928")
    draw = ImageDraw.Draw(canvas)

    def point(a, b):
        return (round(24 + (a - l) * scale), round(30 + (b - t) * scale))

    start, end = point(0, 0), point(im.width, im.height)
    draw.rectangle([start, end], outline="#62e8da", width=2)
    draw.rectangle([point(x, y), point(x + w, y + h)], outline="#ff9e50", width=3)
    a, b = point(im.width / 2, im.height / 2)
    c, d = point(x + w / 2, y + h / 2)
    draw.line((a, b, c, d), fill="#ff9e50", width=2)
    length = max(1, hypot(c - a, d - b))
    dx, dy = (c - a) / length, (d - b) / length
    for sign in (1, -1):
        draw.line(
            (c, d, c - 12 * dx + sign * 5 * dy, d - 12 * dy - sign * 5 * dx),
            fill="#ff9e50",
            width=2,
        )
    gap = round(hypot(max(0, x - im.width, -x - w), max(0, y - im.height, -y - h)), 2)
    parent = item["path"].rpartition("/")[0] or "(root)"
    draw.text((10, 7), "DIAGRAM ONLY  |  Screen / offscreen node", fill="#62e8da")
    draw.text((10, 312), f"Gap {gap}px   Parent: {parent[-54:]}", fill="#ff9e50")
    item.update(evidenceType="diagram", edgeDistance=gap, parent=parent)
    return canvas


def _box(rect, width, height):
    x, y, w, h = rect
    l, t, r, b = (
        max(x, 0),
        max(y, 0),
        min(x + max(1, w), width),
        min(y + max(1, h), height),
    )
    if r <= l or b <= t:
        return None
    return (max(0, l - 32), max(0, t - 32), min(width, r + 32), min(height, b + 32))


class ReviewFrames(dict):
    """Keep small edge crops while this verification owns the frame buffers."""

    def __init__(self):
        super().__init__()
        self.crops = {}
        self.remaining = 12 * 1024 * 1024
        self.count = 0

    def remember(self, frame, image, nodes):
        width, height = image.size
        if width * height < 262144:
            return
        for node in nodes:
            if self.count >= 1024 or self.remaining <= 0:
                return
            if node.get("hidden") or not node.get("rect"):
                continue
            x, y, w, h = node["rect"]
            if x >= 0 and y >= 0 and x + w <= width and y + h <= height:
                continue
            box = _box(node["rect"], width, height)
            if not box or box in self.crops.get(frame, {}):
                continue
            l, t, r, b = box
            cost = (r - l) * (b - t) * 4
            if cost <= min(self.remaining, 256 * 1024):
                self.crops.setdefault(frame, {})[box] = image.crop(box)
                self.remaining -= cost
                self.count += 1


def evidence(folder, items, crops=None):
    if not items:
        return
    with Image.open(folder / "offline.png") as im:
        for index, item in enumerate(items):
            box = _box(item["rect"], im.width, im.height)
            if box is None:
                if item.get("kind") != "offscreen":
                    continue
                image = _diagram(im, item)
            else:
                if item.get("actual") == "missing":
                    continue
                saved = (crops or {}).get(box)
                image = saved.copy() if saved is not None else im.crop(box)
                image.thumbnail((512, 512))
                item.update(cropBox=box, evidenceType="crop")
            path = folder / f"issue-{index}.png"
            if path.is_symlink():
                raise ValueError("Invalid evidence path")
            image.save(path)
            item.update(crop=path.name)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def identity(item):
    return tuple(
        item.get(k)
        for k in (
            "case",
            "size",
            "kind",
            "path",
            "fileID",
            "otherID",
            "other",
            "relation",
        )
    )


def review(output, options, verify=False, force=False, *, mode="auto", trusted=None):
    output = output.resolve()
    version = key(
        [
            digest(Path(__file__)),
            digest(Path(relations.__file__)),
            digest(Path(baseline.__file__)),
            digest(Path(constraints.__file__)),
            digest(Path(quality.__file__)),
            options,
        ]
    )
    for field, default in (("driftTolerance", 3), ("stretchRatio", 1.25)):
        value = options.get(field, default)
        if type(value) not in (float, int) or not value >= (
            1 if field == "stretchRatio" else 0
        ):
            raise ValueError("Invalid " + field)
    checked = 0
    samples = {}
    coverage = []
    exemptions = []
    audit = constraints.Exemptions(options)
    rows = read(output / "suite.json")
    from atlas_records import Records

    records = Records(output, "checks", len(rows))
    issues = []
    prepared = []
    batches = defaultdict(dict)
    for row in rows:
        size = f"{row['width']}x{row['height']}"
        folder = output / row["case"] / size
        geometry_only = bool(row.get("geometryOnly"))
        if not folder.resolve().is_relative_to(output):
            raise ValueError("Invalid preview folder")
        outputs = (trusted or {}).get((row["case"], size))
        if outputs is None:
            outputs = read(folder / "offline.stamp")["outputs"]
            expected = [digest(folder / "offline.json")]
            if not geometry_only:
                expected.insert(0, digest(folder / "offline.png"))
            if outputs != expected and not (
                geometry_only and outputs == [None] + expected
            ):
                raise ValueError("Invalid preview, run verify")
        if geometry_only:
            outputs = [None, outputs[-1]]
        layout = relations.layout_group(row, size, options)
        batch = (row["case"], layout)
        prepared.append((row, size, folder, outputs, batch))
        if not layout:
            continue
        file = folder / "relations.json"
        mark = key([version, outputs[1], size])
        try:
            snapshot = records.read(file)
            nodes = snapshot["nodes"]
            valid = snapshot["signature"] == key([mark, nodes])
        except (OSError, ValueError, KeyError, TypeError):
            valid = False
        if force or not valid:
            nodes = relations.profile(
                read(folder / "offline.json")["nodes"],
                row["width"],
                row["height"],
                options,
            )
            records.write(file, dict(nodes=nodes, signature=key([mark, nodes])))
        batches[batch][size] = nodes
    participants = defaultdict(lambda: defaultdict(set))
    comparisons = {
        k: relations.compare(v, options, participants=participants[k])
        for k, v in batches.items()
    }
    for row, size, folder, outputs, batch in prepared:
        drift = comparisons.get(batch, {}).get(size, [])
        local = constraints.locale_options(options, row.get("locale"))
        local["assertions"] = [
            rule
            for rule in options.get("assertions", [])
            if all(
                rule.get(field, actual) == actual
                for field, actual in (
                    ("case", row["case"]),
                    ("size", size),
                    ("layout", batch[1]),
                    ("locale", row.get("locale")),
                )
            )
        ]
        signature = key([version, outputs, size, drift, local])
        cache = folder / "checks.json"
        try:
            record = records.read(cache)
            items = record["items"]
            nodes = record["nodes"]
            valid = (
                record["signature"] == signature
                and record["checksum"] == key([items, nodes])
                and all(
                    "crop" not in item
                    or (
                        item["crop"] == f"issue-{idx}.png"
                        and digest(folder / item["crop"]) == item["sha256"]
                    )
                    for idx, item in enumerate(items)
                )
            )
        except (OSError, ValueError, KeyError, TypeError):
            valid = False
        if force or not valid:
            checked += 1
            frame = read(folder / "offline.json")
            nodes = baseline.snapshot(frame["nodes"], options)
            items = detect(frame, row["width"], row["height"], local) + drift
            baseline.identify(items, frame["nodes"])
            if not row.get("geometryOnly"):
                crops = (
                    trusted.crops.get((row["case"], size))
                    if isinstance(trusted, ReviewFrames)
                    else None
                )
                evidence(folder, items, crops)
            for item in items:
                if "crop" in item:
                    item["sha256"] = digest(folder / item["crop"])
            replay_options = {
                k: v
                for k, v in local.items()
                if type(v) in (int, float, bool) or k == "referenceSize"
            }
            replay_assertions = [
                dict(
                    {
                        k: v
                        for k, v in rule.items()
                        if k in ("kind", "edge", "axis", "value", "tolerance")
                    },
                    id=rule.get("id", str(i)),
                )
                for i, rule in enumerate(local["assertions"])
            ]
            records.write(
                cache,
                dict(
                    signature=signature,
                    items=items,
                    nodes=nodes,
                    checksum=key([items, nodes]),
                    replayOptions=replay_options,
                    assertions=replay_assertions,
                    layout=batch[1],
                ),
            )
        current = []
        waived = []
        audit.observe(row, size)
        for item in items:
            item["priority"], item["basis"] = classify(item)
            issue = dict(case=row["case"], size=size, **item)
            waived_by = audit.match(issue, row)
            if waived_by:
                waived.append(item["issueId"])
                exemptions.append(dict(issue=issue, **waived_by))
            else:
                current.append(issue)
        constraints.causes(current)
        issues.extend(current)
        matched = participants[batch][size]
        comparable = bool(matched)
        token, sample = baseline.sample(
            row, size, nodes, current, version, outputs, batch[1], comparable
        )
        if token in samples:
            raise ValueError("Duplicate verification scope")
        sample["waived"] = waived
        sample["compared"] = sorted(
            subject
            for subject, n in nodes.items()
            if (n["path"], str(n["fileID"])) in matched
        )
        sample["relationCandidates"] = len(batches.get(batch, {}).get(size, []))
        samples[token] = sample
        if (output / "approved" / (token + ".png")).is_file():
            row["approvedImage"] = "approved/" + token + ".png"
        entry = quality.coverage(row, sample, options)
        sample["unavailable"] = {
            axis: status["reasons"]
            for axis, status in entry["dimensions"].items()
            if not status["comparable"]
        }
        sample["unknown"] = entry["reasons"]
        coverage.append(entry)
    for item in issues:
        item["riskReason"] = (
            "explicit assertion"
            if item["kind"] == "assertion"
            else "critical content"
            if item.get("critical")
            else "interactive control"
            if item.get("interactive")
            else "content loss"
            if item["kind"] in ("text-overflow", "missing-glyph", "text-clipped")
            else "estimated layout risk"
        )
        item["groupId"] = key([item["case"], item["issueId"]])[:20]

    def severity(item):
        return (
            ("high", "medium", "review").index(item["priority"]),
            -int(item.get("critical", False)),
            -int(item.get("interactive", False)),
            item.get("visibleRatio", 1),
            -item.get("fraction", 0),
            -item.get("pixels", 0),
            -item.get("affectedDescendants", 0),
        )

    first = {}
    for i in issues:
        first.setdefault(i["groupId"], i["size"])
    records.flush()
    issues.sort(key=severity)
    report = output / "issues.json"
    groups = {}
    for item in issues:
        group = groups.setdefault(
            item["groupId"],
            dict(
                case=item["case"],
                groupId=item["groupId"],
                firstSize=first[item["groupId"]],
                worstSize=item["size"],
                kind=item["kind"],
                path=item["path"],
                fileID=item["fileID"],
                priority=item["priority"],
                basis=item["basis"],
                **{
                    k: item[k]
                    for k in (
                        "other",
                        "otherID",
                        "assertion",
                        "relation",
                        "expected",
                        "actual",
                        "firstAffectedAncestor",
                        "firstFailure",
                        "controlKind",
                        "graphic",
                        "affectedDescendants",
                        "riskReason",
                        "rect",
                        "visibleRatio",
                        "minimum",
                        "fontSize",
                        "requested",
                        "ratio",
                        "widthScale",
                        "reason",
                        "firstMissingCluster",
                        "coverageMethod",
                        "sampledPixels",
                        "pixels",
                        "sides",
                        "evidenceType",
                        "edgeDistance",
                        "node",
                    )
                    if k in item
                },
                sizes=[],
            ),
        )
        group["sizes"].append(item["size"])
        if "crop" in item and "example" not in group:
            group["example"] = "/".join([item["case"], item["size"], item["crop"]])
    save_report(output / "groups.json", list(groups.values()))
    save_report(report, issues)
    save_report(output / "exemptions.json", exemptions)
    audit_report = audit.report()
    save_report(output / "exemption-audit.json", audit_report)
    retain(
        output,
        "checks",
        (
            output / i["case"] / i["size"] / i["crop"]
            for i in issues + [v["issue"] for v in exemptions]
            if "crop" in i
        ),
    )
    from atlas_report import publish

    html = publish(output, rows, list(groups.values()))
    coverage_summary = quality.summarize_coverage(coverage)
    unknown = coverage_summary["unknown"]
    save_report(output / "coverage.json", coverage_summary)
    changes = (
        baseline.compare(output, samples, mode, options.get("visual", True))
        if verify
        else {}
    )
    return dict(
        **changes,
        html=html,
        causes=len({(g["case"], g["firstAffectedAncestor"]) for g in groups.values()}),
        unknown=unknown,
        exempted=len(exemptions),
        expiredExemptions=audit_report["counts"].get("expired", 0),
        checked=checked,
        frames=len(rows),
        groups=len(groups),
        issues=len(issues),
        kinds=dict(Counter(i["kind"] for i in issues)),
        priority=dict(Counter(i["priority"] for i in groups.values())),
        report=str(report),
    )
