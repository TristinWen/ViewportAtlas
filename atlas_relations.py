"""Compare geometry in canvas units within a single responsive layout."""

from collections import defaultdict, Counter
from fnmatch import fnmatchcase
from statistics import median


def profile(nodes, w, h, options):
    if not nodes:
        return []
    scale = nodes[0].get("canvasScale", 1)
    counts = Counter(n.get("stableId") or (n["path"], str(n["fileID"])) for n in nodes)
    result = []
    for n in nodes:
        path = n["path"]
        if (
            counts[n.get("stableId") or (path, str(n["fileID"]))] != 1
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
                stableId=n.get("stableId"),
                unit=[round(v / scale, 3) for v in (x, y, a, b, w, h)],
            )
        )
    return result


def layout_group(row, size, options):
    width, height = row["width"], row["height"]
    explicit = options.get("layoutGroups", {})
    if size in explicit:
        return explicit[size]
    orientation = "landscape" if width >= height else "portrait"
    for rule in options.get("breakpoints", []):
        if (
            rule.get("minWidth", 0) <= width <= rule.get("maxWidth", width)
            and rule.get("minHeight", 0) <= height <= rule.get("maxHeight", height)
            and rule.get("orientation", orientation) == orientation
        ):
            return rule["group"]
    return orientation


def comparable(samples, options):
    return len(samples) >= 3 or (
        len(samples) >= 2 and options.get("referenceSize") in samples
    )


def outliers(series, tolerance, reference=None):
    if reference is None and len(series) < 3:
        return []
    center = series[reference] if reference is not None else median(series)
    matched = sum(abs(v - center) <= tolerance for v in series)
    if reference is None and 2 * matched <= len(series):
        return []
    return [
        (idx, round(center, 2), round(value, 2))
        for idx, value in enumerate(series)
        if abs(value - center) >= max(8, 3 * tolerance)
    ]


def outlier(series, tolerance):
    hits = outliers(series, tolerance)
    return hits[0] if len(hits) == 1 else None


def _units(nodes, tolerance):
    units = [n["unit"] for n in nodes]
    if all(max(col) - min(col) <= tolerance for col in zip(*(u[2:4] for u in units))):
        return units
    # A whole subtree may scale uniformly with one axis, beyond canvasScale.
    for axis in (4, 5):
        scaled = [[round(v * units[0][axis] / u[axis], 3) for v in u] for u in units]
        if all(
            max(col) - min(col) <= tolerance for col in zip(*(u[2:4] for u in scaled))
        ):
            return scaled
    return None


def compare(samples, options, *, participants=None):
    """Samples are keyed by size within one case and one layout group."""
    result = defaultdict(list)
    if not comparable(samples, options):
        return result
    reference_size = options.get("referenceSize")
    reference = (
        list(samples).index(reference_size) if reference_size in samples else None
    )
    tol = options.get("driftTolerance", 3)
    by_node = defaultdict(dict)
    for size, nodes in samples.items():
        for n in nodes:
            by_node[n.get("stableId") or (n["path"], str(n["fileID"]))][size] = n
    siblings = defaultdict(list)
    for frames in by_node.values():
        if len(frames) != len(samples):
            continue
        nodes = list(frames.values())
        units = _units(nodes, tol)
        if units is None:
            continue
        if participants is not None:
            for size, node in frames.items():
                participants[size].add((node["path"], str(node["fileID"])))
        nodes = [dict(n, unit=u) for n, u in zip(nodes, units)]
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
                hits = outliers(offsets, tol, reference)
                for idx, expected, actual in hits:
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
                if hits:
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
                if (
                    abs(median(align) if reference is None else align[reference]) > tol
                    or (median(gaps) if reference is None else gaps[reference]) < 0
                ):
                    continue
                for kind, values in (
                    ("alignment-drift", align),
                    ("spacing-drift", gaps),
                ):
                    for idx, expected, actual in outliers(values, tol, reference):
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


def minimize(probe, lower, upper, *, budget=32):
    """Search integer width, length or count. Probe returns True on failure.
    Sample segments before narrowing transitions, retaining non-monotonic failures.
    """
    if lower > upper or budget < 2:
        raise ValueError("Invalid search interval or budget")
    results = {}

    def sample(value):
        if value not in results:
            results[value] = bool(probe(value))

    steps = min(upper - lower, max(1, budget // 2))
    for i in range(steps + 1):
        sample(lower + round((upper - lower) * i / max(1, steps)))
    while len(results) < budget:
        tested = sorted(results)
        choices = [
            (results[a] != results[b], b - a, -a, a, b)
            for a, b in zip(tested, tested[1:])
            if b - a > 1
        ]
        if not choices:
            break
        *_, a, b = max(choices)
        sample((a + b) // 2)
    ordered = sorted(results)
    transitions = [
        (a, b) for a, b in zip(ordered, ordered[1:]) if results[a] != results[b]
    ]
    failed = next((x for x in ordered if results[x]), None)
    passed = min(
        (x for x in ordered if not results[x]),
        key=lambda x: abs(x - (failed if failed is not None else lower)),
        default=None,
    )
    return dict(
        failed=failed,
        passed=passed,
        transitions=transitions,
        tested=len(results),
        exhaustive=len(results) == upper - lower + 1,
        samples=results,
    )
