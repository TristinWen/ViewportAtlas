"""Local findings, blind negative samples and privacy-preserving evidence packages."""

from collections import defaultdict
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import argparse
import json
import re

from frame_cache import key
from project_rules import save

VERDICTS = ("confirmed", "expected", "false-positive", "unknown")


def _read(file):
    return json.loads(file.read_text(encoding="utf8"))


def score(labels, holdout=None):
    """Per-rule precision. Recall needs independently reviewed non-alerted examples."""
    by = defaultdict(lambda: dict(tp=0, fp=0, tn=0, fn=0, unknown=0))
    for item in labels:
        if holdout and item["project"] != holdout:
            continue
        counts = by[item["kind"]]
        if item["verdict"] == "unknown":
            counts["unknown"] += 1
            continue
        actual = item["verdict"] == "confirmed"
        detected = item["detected"]
        counts[("t" if actual == detected else "f") + ("p" if detected else "n")] += 1
    for row in by.values():
        true = row["tp"]
        positives = true + row["fp"]
        observed = true + row["fn"]
        row["precision"] = round(true / positives, 4) if positives else None
        row["recall"] = (
            round(true / observed, 4) if observed and (row["tn"] or row["fn"]) else None
        )
    return dict(holdout=holdout, rules=dict(by), sampleOnly=True)


def _target(root, destination, suffix):
    file = Path(destination) if destination else root / ("review-share" + suffix)
    if file.suffix.lower() != suffix or file.exists() or file.is_symlink():
        raise ValueError("Use a new destination ending in " + suffix)
    file.parent.mkdir(parents=True, exist_ok=True)
    return file


def _evidence(root, destination, images=False):
    groups = _read(root / "groups.json")
    rows = _read(root / "suite.json")
    lookup = {(row["case"], f"{row['width']}x{row['height']}"): row for row in rows}
    entries = []
    frames = {}
    with ZipFile(destination, "x", compression=ZIP_DEFLATED) as archive:
        for i, group in enumerate(groups):
            sample = group.get("worstSize", group["sizes"][0])
            case = group["case"]
            folder = root / case / sample
            if folder.resolve() != folder or not folder.is_relative_to(root):
                raise ValueError("Invalid evidence folder")
            row = lookup[case, sample]
            if folder not in frames:
                stamp = _read(folder / "offline.stamp")
                frame = _read(folder / "offline.json")
                frames[folder] = (
                    frame["nodes"],
                    key(stamp.get("inputs", {})),
                    stamp.get("key"),
                )
            nodes, inputs, version = frames[folder]
            wanted = {group["path"], group.get("other")}
            subset = [
                dict(
                    id=key([n["path"], n["fileID"]])[:16],
                    rect=n["rect"],
                    graphic=n.get("graphic"),
                    hidden=bool(n.get("hidden")),
                )
                for n in nodes
                if n["path"] in wanted
                or any(path and path.startswith(n["path"] + "/") for path in wanted)
            ]
            entry = dict(
                id=key([case, group.get("groupId", i)])[:20],
                kind=group["kind"],
                priority=group["priority"],
                scenario=key([case, row.get("state"), row.get("locale")])[:16],
                size=sample,
                sizes=group["sizes"],
                dependencies=inputs,
                configuration=key(row.get("conditions")),
                version=version,
                nodes=subset,
            )
            if images and group.get("example"):
                source = root / group["example"]
                if (
                    source.resolve() != source
                    or source.parent != folder
                    or not re.fullmatch(r"issue-[0-9]+[.]png", source.name)
                ):
                    raise ValueError("Invalid group evidence")
                entry["evidence"] = f"evidence/{i:04}.png"
                entry["evidenceType"] = group.get("evidenceType", "crop")
                archive.write(source, entry["evidence"])
            entries.append(entry)
        archive.writestr(
            "review.json",
            json.dumps(dict(schema=1, groups=entries), separators=(",", ":")),
        )
    return dict(groups=len(entries), images=bool(images), path=str(destination))


def run(
    output,
    action,
    *,
    group=None,
    verdict=None,
    reason=None,
    destination=None,
    images=False,
    holdout=None,
    case=None,
    size=None,
    node=None,
    kind=None,
    redaction="geometry",
):
    root = Path(output).resolve()
    if action in ("fixture", "replay"):
        import atlas_fixture

        if action == "replay":
            return atlas_fixture.load(destination)
        dest = _target(root, destination, ".json") if destination else None
        return atlas_fixture.export(root, group, redaction, dest)
    path = root / "feedback.json"
    labels = _read(path) if path.exists() else {}
    if action == "package":
        return _evidence(root, _target(root, destination, ".zip"), images)
    if action == "label":
        if verdict not in VERDICTS or not reason or not reason.strip():
            raise ValueError("Feedback requires a verdict and reason")
        detected = bool(group)
        if detected:
            item = next(
                (i for i in _read(root / "groups.json") if i.get("groupId") == group),
                None,
            )
            if item is None:
                raise ValueError("Unknown group")
            case, kind = item["case"], item["kind"]
            size = item.get("worstSize", item["sizes"][0])
        elif not all((case, size, node, kind)):
            raise ValueError("Non-alerted examples require case, size, node and kind")
        row = next(
            (
                r
                for r in _read(root / "suite.json")
                if r["case"] == case and f"{r['width']}x{r['height']}" == size
            ),
            None,
        )
        if row is None:
            raise ValueError("Unknown sample")
        if not detected:
            if not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", kind):
                raise ValueError("Invalid rule code")
            folder = root / case / size
            if folder.resolve() != folder or not folder.is_relative_to(root):
                raise ValueError("Invalid sample folder")
            if not any(
                n["path"] == node for n in _read(folder / "offline.json")["nodes"]
            ):
                raise ValueError("Unknown node")
            if any(
                (i["case"], i["size"], i["path"], i["kind"]) == (case, size, node, kind)
                for i in _read(root / "issues.json")
            ):
                raise ValueError("Use the detected group for this finding")
        project = key(row.get("projectId") or str(root))[:16]
        identity = key(
            [project, case, group] if group else [project, case, size, node, kind]
        )[:24]
        labels[identity] = dict(
            project=project,
            kind=kind,
            detected=detected,
            verdict=verdict,
            reason=reason,
            group=group,
            case=case,
            size=size,
            node=node,
            runId=row.get("runId"),
        )
        save(path, labels)
        return dict(label=identity, project=project, total=len(labels))
    if action == "score":
        return score(labels.values(), holdout)
    if action == "export":
        dest = _target(root, destination, ".json")
        data = [
            {k: i[k] for k in ("project", "kind", "detected", "verdict")}
            for i in labels.values()
        ]
        save(dest, data)
        return dict(count=len(data), path=str(dest))
    raise ValueError("Unknown feedback action")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "action", choices=["label", "export", "score", "package", "fixture", "replay"]
    )
    parser.add_argument("--verdict", choices=VERDICTS)
    parser.add_argument(
        "--redaction", choices=["geometry", "lengths"], default="geometry"
    )
    parser.add_argument(
        "--images",
        action="store_true",
        help="Include local evidence which may expose private content",
    )
    for option in (
        "group",
        "reason",
        "holdout",
        "destination",
        "case",
        "size",
        "node",
        "kind",
    ):
        parser.add_argument("--" + option)
    print(json.dumps(run(**vars(parser.parse_args())), ensure_ascii=False))
