"""Conservative offline layout hints. Rectangles use top-left pixel coordinates."""

from collections import Counter, defaultdict
from fnmatch import fnmatchcase
from pathlib import Path
from atlas_suite import read
from project_rules import save


def detect(frame, w, h, options):
    tolerance = options.get("tolerance", 2)
    if not isinstance(tolerance, (int, float)) or tolerance < 0:
        raise ValueError("Invalid tolerance")
    warnings = defaultdict(set)
    for warning in frame["warnings"]:
        path, _, reason = warning.rpartition(": ")
        if reason in (
            "approximate text exceeds rect",
            "legacy vertical overflow truncated text",
        ):
            warnings[path].add("text-overflow")
        if reason.startswith("missing or multi-sprite"):
            warnings[path].add("texture-unresolved")
    issues = []
    groups = defaultdict(list)
    for n in frame["nodes"]:
        path = n["path"]
        if (
            n.get("hidden")
            or not n.get("graphic")
            or any(fnmatchcase(path, p) for p in options.get("ignore", []))
        ):
            continue
        x, y, a, b = n["rect"]

        def add(kind, **extra):
            issues.append(
                dict(kind=kind, path=path, fileID=n["fileID"], rect=n["rect"], **extra)
            )

        if min(a, b) <= 0:
            add("collapsed")
            continue
        if n.get("masked") and not options.get("includeMasked"):
            continue
        excess = max(-x, -y, x + a - w, y + b - h)
        if excess > tolerance:
            add(
                "offscreen"
                if x >= w or y >= h or x + a <= 0 or y + b <= 0
                else "bounds",
                pixels=excess,
            )
        for kind in sorted(warnings[path]):
            add(kind)
        if n["graphic"] == "text":
            siblings = groups[path.rpartition("/")[0]]
            for other in siblings:
                l, t, c, d = other["rect"]
                dx = min(l + c, x + a) - max(l, x)
                dy = min(t + d, y + b) - max(t, y)
                if min(dx, dy) > tolerance and dx * dy >= 0.2 * min(a * b, c * d):
                    add("text-overlap", other=other["path"], otherID=other["fileID"])
            siblings.append(n)
    return issues


def review(output, options):
    rows = read(output / "suite.json")
    issues = []
    for row in rows:
        size = f"{row['width']}x{row['height']}"
        folder = output / row["case"] / size
        if (
            not folder.resolve().is_relative_to(output.resolve())
            or not (folder / "offline.png").is_file()
        ):
            raise ValueError("Run offline preview first")
        frame = read(folder / "offline.json")
        for item in detect(frame, row["width"], row["height"], options):
            issues.append(dict(case=row["case"], size=size, **item))
    report = output / "issues.json"
    save(report, issues)
    return dict(
        frames=len(rows),
        issues=len(issues),
        kinds=dict(Counter(i["kind"] for i in issues)),
        report=str(report),
    )
