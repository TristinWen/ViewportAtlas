"""Local impact planning, change isolation and deterministic probe runs."""

from collections import defaultdict
from itertools import combinations, product
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import os, subprocess

from atlas_focus import read
from atlas_inputs import load_manifest
from frame_cache import key
from project_rules import save


def git_paths(root, base):
    if base.startswith("-") or not base.strip():
        raise ValueError("Invalid revision")

    def git(*args):
        return subprocess.check_output(
            ["git", "-C", str(root), *args], timeout=30, stderr=subprocess.PIPE
        ).decode("utf8")

    rev = git("rev-parse", "--verify", "--end-of-options", base + "^{commit}").strip()
    prefix = git("rev-parse", "--show-prefix").strip()
    changes = git(
        "diff", "--no-ext-diff", "--no-renames", "--name-only", "-z", rev, "--", "."
    )
    return [x.removeprefix(prefix) for x in changes.split("\0") if x] + [
        x
        for x in git(
            "ls-files", "-z", "--others", "--exclude-standard", "--", "."
        ).split("\0")
        if x
    ]


def impact(root, config, out, changes):
    graph = read(out / "dependencies.json", {})
    frames = read(out / "suite.json", [])
    scope = {c["id"] + "/" + s for c in config["cases"] for s in config["sizes"]}
    reasons = defaultdict(set)
    uncertain = []
    inputs = {os.path.normcase(k): v for k, v in graph.items()}
    if not frames or any(
        f.get("manifestKey") != key(config)
        or f.get("projectId") != key(os.path.normcase(str(root)))[:20]
        for f in frames
    ):
        uncertain.append("missing index or changed plan")
    for value in changes:
        file = (root / value).resolve()
        if not file.is_relative_to(root):
            raise ValueError("Path outside project")
        rel = file.relative_to(root).as_posix()
        targets = inputs.get(os.path.normcase(rel), ())
        if not targets or file.suffix.lower() in (".cs", ".asmdef", ".dll"):
            uncertain.append(rel)
        for t in targets:
            if t in scope:
                reasons[t].add(rel)
    selection = scope if uncertain else scope.intersection(reasons)
    plan = dict(
        frames=sorted(selection),
        untested=sorted(scope - selection),
        reasons={k: sorted(v) for k, v in reasons.items()},
        fallback=uncertain,
    )
    save(out / "impact.json", plan)
    return dict(
        affected=len(selection),
        total=len(scope),
        fallback=uncertain[:3],
        untested=len(scope - selection),
        sample=sorted(selection)[:3],
        report=str(out / "impact.json"),
    )


def pairwise(axes, required=()):
    keys = list(axes)
    if not keys or any(not isinstance(v, list) or not v for v in axes.values()):
        raise ValueError("Empty axes")
    from math import prod

    if prod(map(len, axes.values())) > 4096 or len(keys) > 12:
        raise ValueError("Split the scenario matrix")
    values = [dict(zip(keys, t)) for t in product(*axes.values())]

    def pairs(value):
        return set(combinations([(k, key(value[k])) for k in keys], min(2, len(keys))))

    todo = {i: pairs(x) for i, x in enumerate(values)}
    missing = set.union(*todo.values())
    selected = []

    def take(i):
        if i not in todo:
            return
        missing.difference_update(todo.pop(i))
        selected.append(values[i])

    for row in required:
        take(values.index(row))
    while missing:
        take(max(todo, key=lambda i: len(todo[i] & missing)))
    return dict(total=len(values), selected=selected, omitted=len(todo), pairCoverage=1)


def changed(data, patch):
    if not isinstance(data, dict) or not isinstance(patch, dict):
        return deepcopy(patch)
    result = deepcopy(data)
    for name, value in patch.items():
        if name == "overrides" and name in data:
            result[name].extend(value)
        else:
            result[name] = changed(data.get(name), value)
    return result


def _brackets(test, low, high, samples):
    """Sample the entire interval, then bisect each observed state transition."""
    if any(type(n) is not int for n in (low, high, samples)) or not (
        0 <= low <= high and 2 <= samples <= 128
    ):
        raise ValueError("Invalid probe range or samples")
    seen = {}

    def failed(n):
        if n not in seen:
            seen[n] = bool(test(n))
        return seen[n]

    grid = sorted({low + (high - low) * i // (samples - 1) for i in range(samples)})
    for n in grid:
        failed(n)
    brackets = []
    for a, b in zip(grid, grid[1:]):
        if failed(a) == failed(b):
            continue
        while b - a > 1:
            mid = (a + b) // 2
            if failed(mid) == failed(a):
                a = mid
            else:
                b = mid
        passed, failure = (b, a) if failed(a) else (a, b)
        brackets.append(dict(passed=passed, failed=failure))
    first = min((v for v, bad in seen.items() if bad), default=None)
    previous = first - 1 if first is not None and first > low else None
    return dict(
        failure=first,
        previousPass=previous,
        brackets=brackets,
        nonMonotonic=len(brackets) > 1,
        sampled=len(seen),
        exhaustive=len(seen) == high - low + 1,
        scope="sampled brackets only",
    )


def _input_probe(data, options):
    """Build patches from an existing, already expanded manifest case."""
    axis = options.get("axis")
    fields = {"text": {"text", "path"}, "items": {"mount"}}
    if axis not in fields or options.keys() - fields[axis] - {
        "axis",
        "size",
        "range",
        "scope",
    }:
        raise ValueError("Expected text or items breakpoint options")
    scope = options.get("scope", [])
    if not isinstance(scope, list) or len(scope) > 16:
        raise ValueError("Invalid composition scope")

    def locate(root):
        current = root
        for i, index in enumerate(scope):
            children = current.get("children" if i else "composition", [])
            if type(index) is not int or not 0 <= index < len(children):
                raise ValueError("Unknown composition scope")
            current = children[index]
        return current

    target = locate(data)
    if axis == "text":
        path = options.get("path")
        if not isinstance(path, str) or not path:
            raise ValueError("Text breakpoint requires a node path")
        original = target.get("nodes", {}).get(path)
        source = options.get(
            "text", original.get("text") if isinstance(original, dict) else original
        )
        if not isinstance(source, str) or len(source) > 16384:
            raise ValueError("Provide a text fixture up to 16384 characters")
        length = len(source)

        def update(current, n):
            nodes = current.setdefault("nodes", {})
            fields = nodes.get(path)
            nodes[path] = (
                dict(fields, text=source[:n])
                if isinstance(fields, dict)
                else source[:n]
            )

    else:
        mount = options.get("mount")
        if not isinstance(mount, str) or not mount:
            raise ValueError("Items breakpoint requires a mount")
        key = "children" if scope else "composition"
        count = sum(entry["mount"] == mount for entry in target.get(key, []))
        repeaters = [
            i
            for i, row in enumerate(target.get("repeaters", []))
            if row["container"] == mount
        ]
        if bool(count) + len(repeaters) != 1:
            raise ValueError("Expected a single populated list at mount " + mount)
        length = count or len(target["repeaters"][repeaters[0]]["items"])

        def update(current, n):
            if repeaters:
                index = repeaters[0]
                row = current["repeaters"][index]
                if n:
                    row["items"] = row["items"][:n]
                else:
                    current["repeaters"].pop(index)
                    if "layout" in row:
                        current.setdefault("layouts", {})[mount] = row["layout"]
            else:
                keep = []
                for child in current[key]:
                    if child["mount"] == mount:
                        if not n:
                            continue
                        n -= 1
                    keep.append(child)
                current[key] = keep

    bounds = options.get("range", [0, length])
    if (
        not isinstance(bounds, list)
        or len(bounds) != 2
        or any(type(n) is not int or not 0 <= n <= length for n in bounds)
    ):
        raise ValueError("Breakpoint range exceeds fixture length")

    def patch(n):
        if scope:
            result = {"composition": deepcopy(data["composition"])}
        elif axis == "text":
            result = {}
        elif repeaters:
            result = {"repeaters": deepcopy(data["repeaters"])}
        else:
            result = {"composition": list(data["composition"])}
        update(locate(result), n)
        return dict(data=result)

    return bounds, patch


def _breakpoint(base, args, probe, trace):
    from viewportatlas import size

    options = read(args.options) if getattr(args, "options", None) else None
    if options is None:
        axis = "width"
        bounds = args.width
        height = args.height
        if not bounds or not height:
            raise ValueError(
                "Specify --width and --height, or --options for text/items"
            )
        for w in bounds:
            size(f"{w}x{height}")

        def patch(n):
            return {}

        def sizes(n):
            return [f"{n}x{height}"]
    else:
        if (
            not isinstance(options, dict)
            or getattr(args, "width", None)
            or getattr(args, "height", None) is not None
        ):
            raise ValueError("Use either --options or --width and --height")
        axis = options.get("axis")
        bounds, patch = _input_probe(base["cases"][0].get("data", {}), options)
        selected = options.get("size", base["sizes"][0])
        if not isinstance(selected, str):
            raise ValueError("Expected a size string")
        width, height = size(selected)

        def sizes(n):
            return [f"{width}x{height}"]

    def fails(n):
        issues = probe(str(n), patch(n), sizes(n))
        item = trace[-1]
        if item["unknown"]:
            raise ValueError(f"Missing evidence at {axis} {n}")
        hit = any(
            i["kind"] == args.kind and args.match.casefold() in i["path"].casefold()
            for i in issues.values()
        )
        item.update(value=n, failed=hit)
        # Keep full inputs only for the reproducible adjacent witnesses.
        item.pop("input", None)
        return hit

    result = _brackets(fails, *bounds, args.samples)
    result.update(axis=axis, kind=args.kind, match=args.match)
    witnesses = {result["failure"], result["previousPass"]}
    if result["brackets"]:
        witnesses.update(result["brackets"][0].values())
    for row in trace:
        if row["value"] in witnesses:
            row["input"] = patch(row["value"])
    if axis == "width":
        for field in ("failure", "previousPass"):
            if result[field] is not None:
                result[field] = [result[field], height]
    else:
        result["size"] = sizes(0)[0]
    return result


def _trial_patches(spec):
    """Expand one property at a time. Never synthesize visibility changes."""
    from atlas_devices import condition
    from offline_overrides import FIELDS, validate_property

    if not isinstance(spec, dict) or not 1 <= len(spec) <= 24:
        raise ValueError("Provide 1..24 named trial patches")
    if set(spec) != {"candidates"} or isinstance(spec["candidates"], dict):
        return spec
    entries = spec["candidates"]
    if not isinstance(entries, list) or not 1 <= len(entries) <= 24:
        raise ValueError("Provide 1..24 trial candidates")
    result = {}
    for i, entry in enumerate(entries, 1):
        if not isinstance(entry, dict) or entry.keys() - {
            "path",
            "field",
            "values",
            "when",
        }:
            raise ValueError("Invalid trial candidate")
        name, field, values = entry.get("path"), entry.get("field"), entry.get("values")
        if not isinstance(name, str) or not name or not isinstance(field, str):
            raise ValueError("Specify a node path and layout field")
        if not isinstance(values, list) or not 1 <= len(values) <= 24 - len(result):
            raise ValueError("Provide 1..24 total candidate values")
        for j, value in enumerate(values, 1):
            if field in FIELDS:
                if (
                    not isinstance(value, list)
                    or len(value) != (3 if field == "scale" else 2)
                    or any(
                        type(v) not in (int, float) or not abs(v) <= 1e7 for v in value
                    )
                    or field == "scale"
                    and 0 in value[:2]
                ):
                    raise ValueError("Invalid trial vector")
            elif field in ("fontSize", "spacing", "padding"):
                validate_property(field, value)
            else:
                raise ValueError("Expected a geometry or typography field")
            rule = {"path": name, field: value}
            if "when" in entry:
                rule["when"] = condition(entry["when"])
            result[f"{i}.{field}.{j}"] = {"data": {"overrides": [rule]}}
    return result


def _visible_nodes(output, case, sizes):
    result = set()
    for size in sizes:
        for node in read(output / case / size / "offline.json")["nodes"]:
            rect = node.get("visibleRect", node["rect"])
            if node.get("drawn") and min(rect[2:]) > 0:
                result.add((size, node.get("stableId", node["path"])))
    return result


def _assess(initial, after, hidden, unknown):
    added = after.keys() - initial.keys()
    gone = initial.keys() - after.keys()
    worse = [
        k
        for k in after.keys() & initial.keys()
        if isinstance(after[k].get("pixels"), (int, float))
        and after[k]["pixels"] > (initial[k].get("pixels") or 0)
    ]
    evidence = dict(
        added=sorted(added),
        absent=sorted(gone),
        worse=sorted(worse),
        lostVisibility=sorted(hidden),
    )
    score = dict(
        absent=len(gone),
        new=len(added),
        worse=len(worse),
        lostVisibility=len(hidden),
        unknown=unknown,
        eligible=bool(gone and not (added or worse or hidden or unknown)),
    )
    return evidence, score


def experiment(root, manifest, out, checks, args):
    from atlas_suite import execute
    from atlas_checks import review

    original = load_manifest(manifest, root)
    cases = [x for x in original["cases"] if x["id"] == args.case]
    if len(cases) != 1:
        raise ValueError("Specify one case")
    base = dict(
        original,
        cases=[{k: v for k, v in cases[0].items() if k not in ("pseudo", "keyframe")}],
    )
    base.pop("profile", None)
    if original.get("profile"):
        from atlas_devices import device_for

        base["devices"] = {
            s: device_for(original, *map(int, s.split("x"))) for s in base["sizes"]
        }
    trace = []
    with TemporaryDirectory() as tmp:
        tmp = Path(tmp)

        def probe(label, changes, sizes):
            if not isinstance(changes, dict) or set(changes) - {
                "data",
                "device",
                "fillRoot",
                "reference",
            }:
                raise ValueError("Unsupported trial property")
            work = deepcopy(base)
            work["sizes"] = sizes
            for k, v in changes.items():
                owner = work["cases"][0] if k in ("data", "fillRoot") else work
                owner[k] = changed(owner.get(k, {}), v)
            save(tmp / "trial.json", work)
            output = tmp / "run"
            proofs = {}
            execute(
                root,
                tmp / "trial.json",
                output,
                "offline",
                geometry=args.geometry_only,
                trusted=proofs,
            )
            status = review(output, checks, False, trusted=proofs)
            found = read(output / "issues.json")

            def item_id(i):
                return key(
                    [
                        i.get(k)
                        for k in (
                            "size",
                            "kind",
                            "path",
                            "other",
                            "fileID",
                            "assertion",
                        )
                    ]
                )[:16]

            index = {
                item_id(i): {
                    k: i[k]
                    for k in ("kind", "path", "size", "priority", "pixels")
                    if k in i
                }
                for i in found
            }
            trace.append(
                dict(
                    name=label,
                    sizes=sizes,
                    issues=index,
                    unknown=status["unknown"],
                    input=changes,
                )
            )
            return index

        if args.command == "breakpoint":
            result = _breakpoint(base, args, probe, trace)
        else:
            spec = _trial_patches(read(args.options))
            initial = probe("original", {}, base["sizes"])
            initial_unknown = trace[-1]["unknown"]
            before = _visible_nodes(tmp / "run", args.case, base["sizes"])
            scores = []
            for name, patch in spec.items():
                after = probe(name, patch, base["sizes"])
                hidden = before - _visible_nodes(tmp / "run", args.case, base["sizes"])
                evidence, score = _assess(
                    initial, after, hidden, max(initial_unknown, trace[-1]["unknown"])
                )
                trace[-1].update(evidence)
                scores.append(dict(name=name, **score))
            scores.sort(
                key=lambda v: (
                    not v["eligible"],
                    v["unknown"],
                    v["new"],
                    v["worse"],
                    v["lostVisibility"],
                    -v["absent"],
                )
            )
            choice = next((s["name"] for s in scores if s["eligible"]), None)
            result = dict(
                initial=len(initial),
                options=scores,
                selectionOnly=True,
                recommended=choice,
                geometryOnly=args.geometry_only,
            )
            if choice:
                result["replay"] = {choice: spec[choice]}
    target = out / (args.command + ".json")
    save(target, dict(case=args.case, trials=trace, **result))
    return dict(**result, report=str(target))


def plan_samples(output, count):
    rows = read(output / "suite.json", [])
    if count < 1 or not rows:
        raise ValueError("Run verify first and request a positive count")
    history = read(output / "sampling.json", {})
    seen = history.get("seen", {})
    turn = history.get("turn", 0) + 1
    risks = {
        (r["case"], r["size"])
        for r in read(output / "issues.json", [])
        if r["priority"] == "high"
    }

    def rank(row):
        name = row["case"]
        size = f"{row['width']}x{row['height']}"
        uid = name + "/" + size
        score = turn - seen.get(uid, 0)
        reasons = []
        for yes, bonus, reason in [
            ((name, size) in risks, 4, "critical"),
            (row.get("quality", {}).get("needsReview"), 3, "uncertain"),
            (row.get("offlineRendered"), 2, "changed"),
        ]:
            if yes:
                score += bonus
                reasons.append(reason)
        return dict(frame=uid, score=score, reasons=reasons or ["rotation"])

    chosen = sorted(map(rank, rows), key=lambda r: (-r["score"], r["frame"]))[:count]
    for row in chosen:
        seen[row["frame"]] = turn
    save(output / "sampling.json", dict(seen=seen, turn=turn))
    return dict(recommended=chosen, untested=len(rows) - len(chosen), captured=0)


def run(args, root, manifest, out, checks):
    if args.command == "sample":
        return plan_samples(out, args.limit)
    if args.command == "matrix":
        result = pairwise(**read(args.options))
        save(out / "matrix.json", result)
        return dict(
            selected=len(result["selected"]),
            omitted=result["omitted"],
            report=str(out / "matrix.json"),
        )
    if args.command == "impact":
        changes = args.changed or git_paths(root, args.since)
        return impact(root, load_manifest(manifest, root), out, changes)
    return experiment(root, manifest, out, checks, args)
