"""Conservative offline layout hints. Rectangles use top-left pixel coordinates."""

from collections import Counter, defaultdict
from fnmatch import fnmatchcase
from hashlib import sha256
from pathlib import Path

from PIL import Image

from atlas_suite import read
from frame_cache import key
from output_retention import retain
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
        tmp = n.get("tmp")
        if tmp and tmp.get("overflowFlag"):
            add("text-overflow", excess=tmp["excess"])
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
            siblings = groups[path.rpartition("/")[0]]
            for other in siblings:
                l, t, c, d = other["rect"]
                dx = min(l + c, x + a) - max(l, x)
                dy = min(t + d, y + b) - max(t, y)
                if min(dx, dy) > tolerance and dx * dy >= 0.2 * min(a * b, c * d):
                    add("text-overlap", other=other["path"], otherID=other["fileID"])
            siblings.append(n)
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
        item.get(k) for k in ("case", "size", "kind", "path", "fileID", "otherID")
    )


def review(output, options, verify=False, force=False):
    output = output.resolve()
    version = key([digest(Path(__file__)), options])
    checked = 0
    baseline = output / "verified.json"
    prior = read(baseline) if verify and baseline.exists() else None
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
        outputs = [digest(folder / ("offline." + ext)) for ext in ("png", "json")]
        if outputs != read(folder / "offline.stamp")["outputs"]:
            raise ValueError("Invalid preview, run verify")
        signature = key([version, outputs, size])
        cache = folder / "checks.json"
        try:
            record = read(cache)
            items = record["items"]
            valid = (
                record["signature"] == signature
                and record["checksum"] == key(items)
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
            items = detect(frame, row["width"], row["height"], options)
            evidence(folder, items)
            for item in items:
                if "crop" in item:
                    item["sha256"] = digest(folder / item["crop"])
            save(cache, dict(signature=signature, items=items, checksum=key(items)))
        for item in items:
            issues.append(dict(case=row["case"], size=size, **item))
    report = output / "issues.json"
    groups = {}
    for item in issues:
        ident = identity(item)
        group = groups.setdefault(
            ident[:1] + ident[2:],
            dict(
                case=item["case"],
                kind=item["kind"],
                path=item["path"],
                fileID=item["fileID"],
                sizes=[],
            ),
        )
        group["sizes"].append(item["size"])
        if "crop" in item and "example" not in group:
            group["example"] = "/".join([item["case"], item["size"], item["crop"]])
    save(output / "groups.json", list(groups.values()))
    save(report, issues)
    retain(
        output,
        "checks",
        (output / i["case"] / i["size"] / i["crop"] for i in issues if "crop" in i),
    )
    changes = {}
    if verify:
        current = {identity(i): i for i in issues}
        previous = {identity(i): i for i in prior or []}
        scope = {(r["case"], f"{r['width']}x{r['height']}") for r in rows}
        delta = dict(added=[], resolved=[], changed=[])
        if prior is not None:
            for k, item in current.items():
                if k not in previous:
                    delta["added"].append(item)
                elif any(
                    item.get(f) != previous[k].get(f)
                    for f in ("rect", "pixels", "sha256")
                ):
                    delta["changed"].append(item)
            for k, item in previous.items():
                if k not in current and k[:2] in scope:
                    delta["resolved"].append(
                        {
                            f: v
                            for f, v in item.items()
                            if f not in ("crop", "sha256", "cropBox")
                        }
                    )
        changes = dict(baseline=prior is None, **{k: len(v) for k, v in delta.items()})
        save(output / "changes.json", delta)
        save(baseline, issues)
    return dict(
        **changes,
        checked=checked,
        frames=len(rows),
        groups=len(groups),
        issues=len(issues),
        kinds=dict(Counter(i["kind"] for i in issues)),
        report=str(report),
    )
