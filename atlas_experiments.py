"""Local impact planning, change isolation and deterministic probe runs."""

from collections import defaultdict
from itertools import combinations, product
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import os, subprocess

from atlas_devices import find_breakpoint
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

            def fails(w, h):
                issues = probe(str(w), {}, [f"{w}x{h}"])
                if trace[-1]["unknown"]:
                    raise ValueError("Missing evidence at width " + str(w))
                return any(
                    i["kind"] == args.kind
                    and args.match.casefold() in i["path"].casefold()
                    for i in issues.values()
                )

            bounds = args.width
            result = find_breakpoint(
                fails, bounds[0], bounds[1], args.height, args.samples
            )
            result["scope"] = "sampled brackets only"
        else:
            spec = read(args.options)
            if not isinstance(spec, dict) or not 1 <= len(spec) <= 24:
                raise ValueError("Provide 1..24 named trial patches")
            initial = probe("original", {}, base["sizes"])
            scores = []
            for name, patch in spec.items():
                after = probe(name, patch, base["sizes"])
                added = after.keys() - initial.keys()
                gone = initial.keys() - after.keys()
                worse = [
                    k
                    for k in after.keys() & initial.keys()
                    if isinstance(after[k].get("pixels"), (int, float))
                    and after[k]["pixels"] > initial[k].get("pixels", 0)
                ]
                trace[-1].update(
                    added=sorted(added), absent=sorted(gone), worse=sorted(worse)
                )
                scores.append(
                    dict(
                        name=name,
                        absent=len(gone),
                        new=len(added),
                        worse=len(worse),
                        unknown=trace[-1]["unknown"],
                    )
                )
            scores.sort(
                key=lambda v: (v["unknown"], v["new"], v["worse"], -v["absent"])
            )
            result = dict(initial=len(initial), options=scores, selectionOnly=True)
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
