"""Resolve immutable suite inputs and audit output freshness without rendering."""

from pathlib import Path
import json

from frame_cache import FrameCache, key
from offline_ui import AssetIndex


def load_manifest(path, root=None):
    config = json.loads(path.read_bytes())
    for case in config["cases"]:
        if isinstance(case.get("data"), str):
            case["data"] = json.loads((path.parent / case["data"]).read_bytes())
    from atlas_devices import profile_sizes

    config["sizes"] = profile_sizes(config)
    from atlas_scenarios import expand_suite

    return expand_suite(config, root)


def freshness(root, manifest, output, *, case=None, size=None):
    report = output / "suite.json"
    if not report.is_file():
        return dict(stale=True, reason="missing suite")
    rows = json.loads(report.read_bytes())
    if not rows:
        return dict(stale=True, reason="no observations")
    run = rows[0].get("runId")
    config = load_manifest(manifest, root)
    expected = key(config)
    cache = FrameCache(AssetIndex(root), False)
    observed = set()
    for row in rows:
        label = f"{row['width']}x{row['height']}"
        if case and (row["case"], label) != (case, size):
            continue
        folder = output / row["case"] / label
        if not folder.resolve().is_relative_to(output) or row.get("runId") != run:
            return dict(stale=True, reason="mixed run or invalid frame", runId=run)
        if row.get("manifestKey") != expected or row.get("projectId") != cache.project:
            return dict(
                stale=True, reason="project, manifest or data changed", runId=run
            )
        if row.get("backend") == "unity":
            return dict(stale=True, reason="native only", runId=run)
        cache.geometry = row.get("geometryOnly", False)
        if not cache.hit(folder, "offline", row.get("inputKey")):
            return dict(stale=True, reason=cache.first_miss["offline"], runId=run)
        observed.add((row["case"], label))
    planned = {(c["id"], s) for c in config["cases"] for s in config["sizes"]}
    if observed != ({(case, size)} if case else planned):
        return dict(stale=True, reason="incomplete scope", runId=run)
    return dict(stale=False, runId=run)
