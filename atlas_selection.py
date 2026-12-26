"""Scope-preserving incremental verification and explicit native representative runs."""

from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
import os

from atlas_devices import device_for
from atlas_focus import read
from frame_cache import key, screen_data
from project_rules import save


def frame_key(row):
    return f"{row['case']}/{row['width']}x{row['height']}"


def _input_signature(config, case, size):
    w, h = map(int, size.split("x"))
    reference = tuple(map(int, config.get("reference", "1125x2436").split("x")))
    device = device_for(config, w, h)
    return key([case["host"], w, h, reference, case.get("fillRoot", True),
                screen_data(case.get("data", {}), w, h, device), device])


def _sources(root, manifest):
    # External data files have already been resolved by load_manifest. Track
    # their real paths, but never include the source text in the report.
    if not manifest:
        return set()
    paths = [manifest, *(manifest.parent/c["data"] for c in read(manifest)["cases"]
                         if isinstance(c.get("data"), str))]
    return {os.path.normcase(p.resolve().relative_to(root).as_posix())
            for p in paths if p.resolve().is_relative_to(root)}


def choose(root, config, out, changes, manifest=None, all_frames=False):
    graph = read(out / "dependencies.json", {})
    rows = read(out / "suite.json", [])
    frames = {frame_key(row): row for row in rows}
    scope = {c["id"] + "/" + s for c in config["cases"] for s in config["sizes"]}
    project = key(os.path.normcase(str(root)))[:20]
    inputs = {os.path.normcase(k):v for k,v in graph.items()}
    sources = _sources(root,manifest)
    reasons = defaultdict(set)
    uncertain = []
    if not graph or not rows or any(row.get("projectId") != project for row in rows):
        uncertain.append("missing dependency index or different project")
    if set(frames) - scope:
        uncertain.append("retired frames require full comparison")
    plan_changed = bool(rows and rows[0].get("manifestKey") != key(config))
    for case in config["cases"]:
        for size in config["sizes"]:
            uid = case["id"] + "/" + size
            row = frames.get(uid)
            if row is None:
                reasons[uid].add("new-frame")
                continue
            if plan_changed:
                if not row.get("portableKey"):
                    uncertain.append("missing input fingerprints")
                    break
                if row["portableKey"] != _input_signature(config,case,size):
                    reasons[uid].add("effective-input-changed")
                if (row.get("state"),row.get("locale")) != (case.get("state"),case.get("locale")):
                    reasons[uid].add("state-or-locale-changed")
                if row.get("conditions",{}).get("fontPolicy","project") != config.get("fontPolicy","project"):
                    reasons[uid].add("font-policy-changed")
                for dep in case.get("dependencies", []):
                    if uid not in inputs.get(os.path.normcase(dep), ()):
                        reasons[uid].add("new-dependency")
    for value in changes:
        file = (root / value).resolve()
        if not file.is_relative_to(root):
            raise ValueError("Path outside project")
        rel = file.relative_to(root).as_posix()
        normalized = os.path.normcase(rel)
        targets = set(inputs.get(normalized, ())) & scope
        if normalized in sources:
            for uid, why in reasons.items():
                if "effective-input-changed" in why:
                    why.add(rel)
            if not targets:
                continue
        if not targets or file.suffix.lower() in (".cs",".asmdef",".dll"):
            uncertain.append(rel)
        for uid in targets:
            reasons[uid].add(rel)
    if all_frames or uncertain:
        for uid in scope:
            reasons[uid].add("explicit-all" if all_frames else "uncertain-dependency")
    selected = set(reasons) & scope
    hosts = defaultdict(list)
    lookup = {case["id"]:case["host"] for case in config["cases"]}
    for uid in sorted(selected):
        case,size = uid.split("/")
        hosts[lookup[case]].append(dict(case=case, size=size))
    return dict(frames=sorted(selected), untested=sorted(scope-selected),
                reasons={k:sorted(v) for k,v in reasons.items()}, hosts=dict(hosts),
                fallback=sorted(set(uncertain)), sourceRunId=rows[0].get("runId") if rows else None,
                risk="unselected frames not verified" if scope-selected else None)


def _project_subset(config, case_ids, sizes):
    # The main manifest has already been expanded. Do not apply locale and
    # keyframe transformations a second time.
    cases = [{k:v for k,v in c.items() if k not in ("pseudo", "keyframe")}
             for c in config["cases"] if c["id"] in case_ids]
    result = dict(config,cases=cases,sizes=list(sizes))
    if result.pop("profile", None) is not None:
        result["devices"] = {s:device_for(config,*map(int,s.split("x"))) for s in sizes}
    return result


def _batches(config, selected):
    sizes = defaultdict(list)
    for case in config["cases"]:
        for size in config["sizes"]:
            if case["id"] + "/" + size in selected:
                sizes[case["id"]].append(size)
    grouped = defaultdict(list)
    for name, dimensions in sizes.items():
        grouped[tuple(dimensions)].append(name)
    for dimensions, names in grouped.items():
        yield _project_subset(config, names, dimensions)


def run_selected(root, config, output, selected, checks, capture=False):
    """Execute exact case/size pairs without replacing the approved suite."""
    from atlas_checks import review
    from atlas_suite import execute

    reports = []
    items, rows, visibility = [],[],set()
    with TemporaryDirectory() as work:
        for idx, subset in enumerate(_batches(config,set(selected))):
            path = Path(work)/"suite.json"
            save(path,subset)
            dest = (output/"native-sample" if capture else Path(work)/"verify")/str(idx)
            proofs = {}
            execute(root,path,dest,"both" if capture else "offline",trusted=proofs)
            report = review(dest,checks,False,trusted=proofs)
            reports.append(dict(issues=report["issues"],unknown=report["unknown"],
                                **(dict(html=report["html"]) if capture else {})))
            items.extend(read(dest/"issues.json"))
            for row in read(dest/"suite.json"):
                rows.append(row)
                if not capture:
                    for node in read(Path(row["folder"])/"offline.json")["nodes"]:
                        if _visible(node):
                            visibility.add((frame_key(row),node.get("stableId",node["path"])))
    return dict(reports=reports,items=items,rows=rows,visible=visibility)


def _visible(node):
    return (node.get("graphic") and not node.get("hidden") and node.get("drawn",True)
            and min(node.get("visibleRect",node["rect"])[2:])>0)


def guard(root, config, output, plan, checks):
    selected = set(plan["frames"])
    prior = read(output/"issues.json",[])
    prior_nodes = set()
    for uid in sorted(selected):
        path = output / uid / "offline.json"
        if path.resolve() != path or not path.is_relative_to(output):
            raise ValueError("Invalid frame path")
        for node in read(path,{}).get("nodes",[]):
            if _visible(node):
                prior_nodes.add((uid,node.get("stableId",node["path"])))
    result = run_selected(root,config,output,selected,checks)
    tested = {frame_key(row) for row in result["rows"]}
    def findings(items):
        return {(i["case"]+"/"+i["size"],i["issueId"]):i for i in items
                if i["case"]+"/"+i["size"] in tested}
    before,after = findings(prior),findings(result["items"])
    def describe(index,keys):
        return [dict(frame=k[0],id=k[1],kind=index[k]["kind"],path=index[k]["path"])
                for k in sorted(keys)]
    worse = [k for k in before.keys() & after.keys()
             if after[k].get("pixels",0) > before[k].get("pixels",0)
             or after[k].get("visibleRatio",1) < before[k].get("visibleRatio",1)
             or (after[k]["priority"]=="high" and before[k]["priority"]!="high")]
    losses = sorted(prior_nodes-result["visible"])
    missing = sorted(selected-tested)
    untested_relations = sorted(k[0] for k,i in before.items() if i.get("basis")=="comparison"
                                and k not in after and any(t.split("/")[0]==i["case"] for t in plan["untested"]))
    new = describe(after,after.keys()-before.keys())
    unknown = sum(r["unknown"] for r in result["reports"])
    return dict(checked=len(tested), original=len(before), remaining=describe(after,after.keys() & before.keys()),
                absent=describe(before,before.keys()-after.keys()), added=new, worse=describe(after,worse),
                lostVisibility=losses, affectedUntested=missing, unverifiedRelations=untested_relations,
                unknown=unknown, adjacentChecks="all nodes and constraints on each selected host",
                passed=bool(tested) and not (new or worse or losses or unknown or missing or untested_relations))

