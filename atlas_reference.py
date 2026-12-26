"""Compare local offline renders with immutable reference captures from a second machine."""

import math
from PIL import Image, ImageStat
from project_rules import digest, save


def canvas_mismatch(offline, live, size):
    """Reject conflicting observations before generating a score or diff."""
    expected = offline.get("canvas")
    actual = live.get("editor")
    if not expected:
        # Legacy reference pairs still require the signed input comparison.
        return None
    if not isinstance(actual, dict) or actual.get("context") != "isolated-preview":
        return "missing editor canvas receipt"
    for field in ("reference", "fillRoot"):
        if expected.get(field) is not None and expected[field] != actual.get(field):
            return "different canvas " + field
    scale = actual.get("scale")
    if (
        not isinstance(scale, (int, float))
        or not math.isfinite(scale)
        or scale <= 0
        or not math.isclose(scale, expected["scale"], rel_tol=1e-5)
    ):
        return "different canvas scale"
    if expected["fillRoot"]:
        root = actual.get("rootSize")
        if (
            not isinstance(root, list)
            or len(root) != 2
            or not all(
                isinstance(v, (int, float))
                and math.isclose(v * scale, axis, abs_tol=1.0)
                for v, axis in zip(root, size)
            )
        ):
            return "different filled root dimensions"
    return None


def regions(diff, nodes):
    totals = {}
    for node in nodes:
        if node.get("hidden") or "rect" not in node:
            continue
        kind = (
            "text"
            if node.get("graphic") == "text"
            else "control"
            if node.get("interactive")
            else "image"
            if node.get("graphic")
            else None
        )
        if not kind:
            continue
        x, y, w, h = node["rect"]
        box = (
            max(0, int(x)),
            max(0, int(y)),
            min(diff.width, math.ceil(x + w)),
            min(diff.height, math.ceil(y + h)),
        )
        if box[0] >= box[2] or box[1] >= box[3]:
            continue
        value = sum(ImageStat.Stat(diff.crop(box)).mean) / 3
        totals.setdefault(kind, []).append((value, node.get("path", "")))
    result = {}
    for kind, errors in totals.items():
        errors.sort()
        result[kind] = dict(
            count=len(errors),
            p95=round(errors[math.ceil(len(errors) * 0.95) - 1][0], 2),
            worst=round(errors[-1][0], 2),
            path=errors[-1][1],
        )
    return result


def compare_saved(root, output, reference):
    from atlas_suite import read
    from compare_ui import delta_stats, layout_stats
    from output_retention import retain

    reference = reference.resolve()
    if reference.is_relative_to(output) or output.is_relative_to(reference):
        raise ValueError("Use separate reference and output directories")

    def index(base):
        data = read(base / "suite.json")
        result = {}
        for row in data:
            pair = (row["case"], f"{row['width']}x{row['height']}")
            if pair in result:
                raise ValueError("Duplicate frame")
            result[pair] = row
        return result

    candidates = index(output)
    native = index(reference)
    records = []
    files = []
    for pair, row in candidates.items():
        folder = output.joinpath(*pair)
        capture = reference.joinpath(*pair)
        record = dict(case=pair[0], size=pair[1], comparable=False)
        records.append(record)
        if pair not in native:
            record["reason"] = "missing native frame"
            continue
        for directory, base in ((folder, output), (capture, reference)):
            if not directory.resolve().is_relative_to(base):
                raise ValueError("Invalid case path")
        info = native[pair]
        if (
            info.get("backend") not in ("unity", "both")
            or not row.get("portableKey")
            or info.get("portableKey") != row["portableKey"]
        ):
            record["reason"] = "different setup or unsigned legacy context"
            continue
        for base, stage in ((capture, "unity"), (folder, "offline")):
            stamp = read(base / (stage + ".stamp"))
            assets = [base / (stage + "." + ext) for ext in ("png", "json")]
            if any(not f.resolve().is_relative_to(base) for f in assets) or stamp[
                "outputs"
            ] != [digest(f) for f in assets]:
                raise ValueError("Corrupt reference or preview")
            if base == capture:
                for rel, expected in stamp["inputs"].items():
                    path = (root / rel).resolve()
                    if (
                        not path.is_relative_to(root)
                        or (digest(path) if path.is_file() else None) != expected
                    ):
                        record["reason"] = "native asset changed"
                        break
        if "reason" in record:
            continue
        offline = read(folder / "offline.json")
        live_receipt = read(capture / "unity.json")
        error = canvas_mismatch(offline, live_receipt, (row["width"], row["height"]))
        if error:
            record["reason"] = error
            continue
        nodes = offline["nodes"]
        with (
            Image.open(capture / "unity.png") as live,
            Image.open(folder / "offline.png") as off,
        ):
            if off.size != live.size or off.size != (row["width"], row["height"]):
                raise ValueError("Invalid frame dimensions")
            diff, metrics = delta_stats(live.convert("RGB"), off.convert("RGB"))
            record.update(metrics, comparable=True, regions=regions(diff, nodes))
            target = folder / "reference-diff.png"
            diff.point(lambda v: min(255, v * 4)).save(target)
            files.append(target)
        record.update(layout_stats(live_receipt, nodes, row["height"]))
    report = output / "reference.json"
    save(report, records)
    retain(output, "reference", files)
    return dict(
        frames=len(records),
        compared=len(files),
        unknown=len(records) - len(files),
        nativeOnly=len(set(native) - set(candidates)),
        report=str(report),
    )
