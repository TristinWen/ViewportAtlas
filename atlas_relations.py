"""Compare geometry in canvas units within a single responsive layout."""

from collections import defaultdict, Counter
from fnmatch import fnmatchcase
from statistics import median


def profile(nodes, w, h, options):
    if not nodes:
        return []
    scale = nodes[0].get("canvasScale", 1)
    counts = Counter(n["path"] for n in nodes)
    result = []
    for n in nodes:
        path = n["path"]
        if (
            counts[path] != 1
            or n.get("hidden")
            or n.get("masked")
            or n.get("scrollAxes")
            or not (n.get("interactive") or n.get("graphic") == "text")
            or any(fnmatchcase(path, p) for p in options.get("ignore", []))
        ):
            continue
        x, y, a, b = n["rect"]
        if min(a, b) <= 0 or a * b >= w * h * 0.5:
            continue
        result.append(
            dict(
                path=path,
                fileID=n["fileID"],
                rect=n["rect"],
                control=bool(n.get("interactive")),
                unit=[round(v / scale, 3) for v in (x, y, a, b, w, h)],
            )
        )
    return result


def outlier(series, tolerance):
    if len(series) < 3:
        return None
    center = median(series)
    unusual = [i for i, value in enumerate(series) if abs(value - center) > tolerance]
    if len(unusual) != 1:
        return None
    index = unusual[0]
    if abs(series[index] - center) < max(8, 3 * tolerance):
        return None
    return index, round(center, 2), round(series[index], 2)


def compare(samples, options):
    """Samples are keyed by size within one case and one layout group."""
    result = defaultdict(list)
    if len(samples) < 3:
        return result
    tol = options.get("driftTolerance", 3)
    by_node = defaultdict(dict)
    for size, nodes in samples.items():
        for n in nodes:
            by_node[n["path"], n["fileID"]][size] = n
    siblings = defaultdict(list)
    for frames in by_node.values():
        if len(frames) != len(samples):
            continue
        nodes = list(frames.values())
        units = [n["unit"] for n in nodes]
        if any(max(col) - min(col) > tol for col in zip(*(u[2:4] for u in units))):
            continue
        first = nodes[0]
        siblings[first["path"].rpartition("/")[0], first["control"]].append(nodes)
        if not first["control"]:
            continue
        for axis in (0, 1):
            # A centered panel translates by half the canvas size change.
            # Only waive edge checks on axes with a stable center-relative offset.
            centered = [u[axis] + (u[axis + 2] - u[axis + 4]) / 2 for u in units]
            if max(centered) - min(centered) <= tol:
                continue
            for far in (False, True):
                offsets = [
                    u[axis + 4] - u[axis] - u[axis + 2] if far else u[axis]
                    for u in units
                ]
                if median(offsets) > 0.2 * median(u[axis + 4] for u in units):
                    continue
                hit = outlier(offsets, tol)
                if hit:
                    idx, expected, actual = hit
                    n = nodes[idx]
                    result[list(samples)[idx]].append(
                        dict(
                            kind="edge-drift",
                            path=n["path"],
                            fileID=n["fileID"],
                            rect=n["rect"],
                            relation=(("left", "right"), ("top", "bottom"))[axis][far],
                            expected=expected,
                            actual=actual,
                        )
                    )
                    break
    for peers in siblings.values():
        for axis in (0, 1):
            cross = 1 - axis
            ordered = sorted(
                peers, key=lambda group: median(n["unit"][axis] for n in group)
            )
            for prior, current in zip(ordered, ordered[1:]):
                align = []
                gaps = []
                for a, b in zip(prior, current):
                    u, v = a["unit"], b["unit"]
                    align.append(
                        v[cross] + v[cross + 2] / 2 - u[cross] - u[cross + 2] / 2
                    )
                    gaps.append(v[axis] - u[axis] - u[axis + 2])
                if abs(median(align)) > tol or median(gaps) < 0:
                    continue
                for kind, values in (
                    ("alignment-drift", align),
                    ("spacing-drift", gaps),
                ):
                    hit = outlier(values, tol)
                    if not hit:
                        continue
                    idx, expected, actual = hit
                    n = current[idx]
                    result[list(samples)[idx]].append(
                        dict(
                            kind=kind,
                            path=n["path"],
                            fileID=n["fileID"],
                            rect=n["rect"],
                            other=prior[idx]["path"],
                            otherID=prior[idx]["fileID"],
                            relation=("row", "column")[axis],
                            expected=expected,
                            actual=actual,
                        )
                    )
    return result
