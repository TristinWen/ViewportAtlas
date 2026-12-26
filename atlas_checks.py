"""Conservative offline layout hints. Rectangles use top-left pixel coordinates."""

from collections import Counter, defaultdict
from fnmatch import fnmatchcase
from hashlib import sha256
from pathlib import Path

from PIL import Image

from atlas_suite import read
import atlas_relations as relations
import atlas_baseline as baseline
import atlas_constraints as constraints
from frame_cache import key
from output_retention import retain
from project_rules import save


def classify(item):
    kind = item["kind"]
    if kind == "assertion":
        return "high", "assertion"
    if item.get("critical") and kind in ("bounds", "text-overflow", "text-clipped", "safe-area", "offscreen"):
        return "high", "geometry" if kind != "text-overflow" else "estimate"
    if kind in ("text-clipped", "text-obscured", "touch-size", "missing-glyph", "small-text"):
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
    for warning in frame["warnings"]:
        if isinstance(warning, dict):
            path = warning.get("path")
            reason = warning.get("message", "")
            if warning.get("code") in ("text-overflow", "texture-unresolved"):
                warnings[path].add(warning["code"])
        else:
            path, _, reason = warning.rpartition(": ")
        if reason in (
            "approximate text exceeds rect",
            "legacy vertical overflow truncated text",
        ):
            warnings[path].add("text-overflow")
        if reason.startswith("missing or multi-sprite"):
            warnings[path].add("texture-unresolved")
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
        if n["graphic"] == "text":
            issues.extend(constraints.font_issues(n, options))
        if important and safe != screen and not sx and not sy:
            losses = constraints.loss(n, safe, "safeArea")
            if losses["pixels"] > tolerance and not constraints.loss(n, screen, "screen")["pixels"]:
                add("safe-area", **losses)
        if important and not (sx or sy):
            for obstacle in root.get("occlusions", []):
                blocked = constraints.intersection(constraints.edges(obstacle), constraints.edges(n["rect"]))
                if constraints.area(blocked):
                    add("display-occlusion", fraction=round(constraints.area(blocked)/(a*b), 3), clip=obstacle)
                    break
        parent = paths.get(path.rpartition("/")[0])
        if options.get("checkParent") and important and parent and not n.get("clip"):
            losses = constraints.loss(n, constraints.edges(parent["rect"]), parent["path"], (sx, sy))
            if losses["pixels"] > tolerance and not constraints.loss(n, screen, "screen")["pixels"]:
                add("parent-overflow", **losses)
        if n.get("clip") and n["graphic"] == "text" and not n.get("interactive"):
            losses = constraints.loss(n, n["clip"], "clip", (sx, sy))
            if losses["pixels"] > tolerance and not constraints.loss(n, screen, "screen")["pixels"]:
                add("text-clipped", clip=n["clip"], **losses)
        tmp = n.get("tmp")
        if tmp and tmp.get("overflowFlag"):
            add("text-overflow", excess=tmp["excess"])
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
                add("control-clipped", clip=n["clip"], **constraints.loss(n, n["clip"], "clip", (sx, sy)))
            left, top, right, bottom = visible
            area = max(0, right - left) * max(0, bottom - top)
            if area and area < w * h * 0.65:
                peers = buttons[path.rpartition("/")[0]]
                for other, (ol, ot, orr, ob), oa in peers.peers(visible, (n, visible, area)):
                    dx = min(right, orr) - max(left, ol)
                    dy = min(bottom, ob) - max(top, ot)
                    if min(dx, dy) > tolerance and dx * dy >= 0.15 * min(area, oa):
                        add(
                            "control-overlap",
                            other=other["path"],
                            otherID=other["fileID"], peer=other.get("_token"),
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
        if excess > tolerance and (
            options.get("strictBounds") or not likely_bleed(n, w, h)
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
            add("text-width", excess=tmp["excess"])
        for kind in sorted(warnings[path]):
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
                    add("text-overlap", other=other["path"], otherID=other["fileID"], peer=other.get("_token"))
    issues.extend(constraints.assertion_issues(frame["nodes"], options, w, h))
    issues.extend(constraints.interaction(frame["nodes"], screen, options))
    for item in issues:
        if any(fnmatchcase(item["path"], p) for p in options.get("critical", [])):
            item["critical"] = True
    return issues


def evidence(folder, items):
    if not items:
        return
    with Image.open(folder / "offline.png") as im:
        for index, item in enumerate(items):
            x, y, w, h = item["rect"]
            l, t, r, b = (
                max(x, 0),
                max(y, 0),
                min(x + max(1, w), im.width),
                min(y + max(1, h), im.height),
            )
            if r <= l or b <= t:
                continue
            box = (
                max(0, l - 32),
                max(0, t - 32),
                min(im.width, r + 32),
                min(im.height, b + 32),
            )
            image = im.crop(box)
            image.thumbnail((512, 512))
            path = folder / f"issue-{index}.png"
            if path.is_symlink():
                raise ValueError("Invalid evidence path")
            image.save(path)
            item.update(crop=path.name, cropBox=box)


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


def review(output, options, verify=False, force=False, *, mode='auto', trusted=None):
    output = output.resolve()
    version = key([digest(Path(__file__)), digest(Path(relations.__file__)),
                   digest(Path(baseline.__file__)), digest(Path(constraints.__file__)), options])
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
    rows = read(output / "suite.json")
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
            if outputs != expected and not (geometry_only and outputs == [None] + expected):
                raise ValueError("Invalid preview, run verify")
        if geometry_only:
            outputs = [None, outputs[-1]]
        layout = options.get("layoutGroups", {}).get(
            size, "landscape" if row["width"] >= row["height"] else "portrait"
        )
        batch = (row["case"], layout)
        prepared.append((row, size, folder, outputs, batch))
        if not layout:
            continue
        file = folder / "relations.json"
        mark = key([version, outputs[1], size])
        try:
            snapshot = read(file)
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
            save(file, dict(nodes=nodes, signature=key([mark, nodes])))
        batches[batch][size] = nodes
    comparisons = {k: relations.compare(v, options) for k, v in batches.items()}
    for row, size, folder, outputs, batch in prepared:
        drift = comparisons.get(batch, {}).get(size, [])
        local = dict(options)
        local.update(options.get("localeFonts", {}).get(row.get("locale"), {}))
        local["assertions"] = [
            rule for rule in options.get("assertions", [])
            if all(rule.get(field, actual) == actual for field, actual in
                   (("case", row["case"]), ("size", size), ("layout", batch[1]), ("locale",row.get("locale"))))
        ]
        signature = key([version, outputs, size, drift, local])
        cache = folder / "checks.json"
        try:
            record = read(cache)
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
                evidence(folder, items)
            for item in items:
                if "crop" in item:
                    item["sha256"] = digest(folder / item["crop"])
            save(cache, dict(signature=signature, items=items, nodes=nodes, checksum=key([items, nodes])))
        current = []
        waived = []
        for item in items:
            item["priority"], item["basis"] = classify(item)
            issue = dict(case=row["case"], size=size, **item)
            waived_by = constraints.waiver(issue, options)
            if waived_by:
                waived.append(item["issueId"])
                exemptions.append(dict(issue=issue, **waived_by))
            else:
                current.append(issue)
        constraints.causes(current)
        issues.extend(current)
        comparable = len(batches.get(batch, {})) >= 3
        token, sample = baseline.sample(row, size, nodes, current, version, outputs, batch[1], comparable)
        if token in samples:
            raise ValueError("Duplicate verification scope")
        sample["waived"] = waived
        samples[token] = sample
        coverage.append(dict(scope=sample["scope"], fingerprint=sample["fingerprint"],
                             result="rendered" if row.get("offlineRendered", True) else "reused",
                             pixels="pending" if row.get("geometryOnly") else "available",
                             crops="unavailable" if row.get("geometryOnly") else "available",
                             relations="comparable" if comparable else "insufficient samples",
                             blocking=bool(row.get("quality", {}).get("blocking"))))
    issues.sort(key=lambda i: ("high", "medium", "review").index(i["priority"]))
    report = output / "issues.json"
    groups = {}
    for item in issues:
        ident = (item["case"], item["size"], item["issueId"])
        group = groups.setdefault(
            ident[:1] + ident[2:],
            dict(
                case=item["case"],
                kind=item["kind"],
                path=item["path"],
                fileID=item["fileID"],
                priority=item["priority"],
                basis=item["basis"],
                **{
                    k: item[k]
                    for k in ("other", "otherID", "relation", "expected", "actual")
                    if k in item
                },
                sizes=[],
            ),
        )
        group["sizes"].append(item["size"])
        if "crop" in item and "example" not in group:
            group["example"] = "/".join([item["case"], item["size"], item["crop"]])
    save(output / "groups.json", list(groups.values()))
    save(report, issues)
    save(output / "exemptions.json", exemptions)
    retain(
        output,
        "checks",
        (output / i["case"] / i["size"] / i["crop"] for i in issues + [v["issue"] for v in exemptions] if "crop" in i),
    )
    from atlas_report import publish

    html = publish(output, rows, list(groups.values()))
    counts = Counter(r["result"] for r in coverage)
    unknown = sum(r["blocking"] for r in coverage)
    save(output / "coverage.json", dict(planned=len(rows), rendered=counts["rendered"],
         reused=counts["reused"], skipped=0, failed=0, unknown=unknown, cases=coverage))
    changes = baseline.compare(output, samples, mode, options.get("visual", True)) if verify else {}
    return dict(
        **changes,
        html=html,
        unknown=unknown,
        exempted=len(exemptions),
        checked=checked,
        frames=len(rows),
        groups=len(groups),
        issues=len(issues),
        kinds=dict(Counter(i["kind"] for i in issues)),
        priority=dict(Counter(i["priority"] for i in groups.values())),
        report=str(report),
    )
