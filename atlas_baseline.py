"""Scope-aware verification. The latest successful sample is independent of approval."""

from collections import Counter
from fnmatch import fnmatchcase
from pathlib import Path
import json
import hashlib
import os
import tempfile

from frame_cache import key
from project_rules import save
from atlas_report import save_report


SCHEMA = 2
AXES = ("geometry", "content", "visibility", "interaction", "appearance")


def _load(path):
    if not path.exists():
        return dict(schema=SCHEMA, frozen=False, approved={}, latest={})
    data = json.loads(path.read_text(encoding="utf8"))
    if data.get("schema") != SCHEMA:
        raise ValueError("Unknown verification schema")
    for token in data.pop("latestRefs", []):
        data["latest"][token] = data["approved"][token]
    return data


def _write(root, store):
    # v1 readers expect a flat list. v2 readers only use the scoped index.
    save_report(
        root / "verified.json",
        [item for frame in store["approved"].values() for item in frame["issues"]],
    )
    # Avoid duplicating the entire approved node set in rolling mode.
    refs = [k for k, v in store["latest"].items() if v is store["approved"].get(k)]
    remaining = {
        k: v for k, v in store["latest"].items() if v is not store["approved"].get(k)
    }
    save(root / "baseline.json", dict(store, latest=remaining, latestRefs=refs))


def _pin(root, store):
    from output_retention import retain

    directory = root / "approved"
    if directory.resolve() != directory:
        raise ValueError("Unsafe baseline image directory")
    kept = []
    for token, frame in store["approved"].items():
        frame.pop("evidence", None)
        digest = frame.get("pixels")
        if not store["frozen"] or not digest:
            continue
        scope = frame["scope"]
        if token != key(scope):
            raise ValueError("Invalid baseline scope")
        target = directory / (token + ".png")
        if target.is_symlink():
            raise ValueError("Invalid baseline image")
        if (
            not target.is_file()
            or hashlib.sha256(target.read_bytes()).hexdigest() != digest
        ):
            source = root / scope["case"] / scope["size"] / "offline.png"
            if (
                source.resolve() != source
                or not source.is_relative_to(root)
                or not source.is_file()
            ):
                continue
            data = source.read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                continue
            directory.mkdir(exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=directory, delete=False) as stream:
                stream.write(data)
            os.replace(stream.name, target)
        frame["evidence"] = target.relative_to(root).as_posix()
        kept.append(target)
    retain(root, "approved", kept)


def manage(output: Path, action: str):
    """Manage the approved scopes in this output directory."""
    root = Path(output).resolve()
    store = _load(root / "baseline.json")
    if action == "accept":
        if not store["latest"]:
            raise ValueError("No successful verification to accept")
        if any(sample.get("unknown") for sample in store["latest"].values()):
            raise ValueError("Resolve missing verification evidence before accepting")
        store["approved"].update(store["latest"])
    elif action == "reset":
        store["approved"].clear()
    elif action == "freeze":
        if not store["approved"]:
            raise ValueError("Verify or accept a baseline before freezing")
        store["frozen"] = True
    elif action == "unfreeze":
        store["frozen"] = False
    elif action != "status":
        raise ValueError("Unknown baseline action")
    if action != "status":
        _pin(root, store)
        _write(root, store)
    return dict(
        action=action,
        frozen=store["frozen"],
        approved=len(store["approved"]),
        latest=len(store["latest"]),
        pinned=sum("evidence" in v for v in store["approved"].values()),
        index=str(root / "baseline.json"),
    )


def _business(node):
    return next(
        (
            node.get(f)
            for f in ("itemKey", "businessKey", "instanceKey")
            if node.get(f) is not None
        ),
        None,
    )


def _base(node):
    return (
        _business(node),
        str(node.get("stableId") or node.get("fileID") or node["path"]),
    )


def snapshot(nodes, options):
    """No raw text or image data. Duplicate prefab IDs fall back to distinct paths."""
    counts = Counter(_base(n) for n in nodes)
    seen = Counter()
    for n in nodes:
        base = _base(n)
        if counts[base] > 1:
            base += (n["path"],)
        token = key([base, seen[base]])[:24]
        seen[base] += 1
        n["_token"] = token
    result = {}
    for n in nodes:
        token = n["_token"]
        tmp = n.get("tmp") or {}
        state = (
            "ignored"
            if any(fnmatchcase(n["path"], p) for p in options.get("ignore", []))
            else "hidden"
            if n.get("hidden")
            else "visible"
        )
        result[token] = dict(
            path=n["path"],
            fileID=n["fileID"],
            state=state,
            geometry=n["rect"],
            content=key(
                [
                    n.get(f)
                    for f in (
                        "textHash",
                        "text",
                        "fontSize",
                        "lineCount",
                        "missingGlyphs",
                    )
                ]
                + [
                    tmp.get(f)
                    for f in ("lines", "lineCount", "fontSize", "overflowFlag")
                ]
            )[:16]
            if n.get("graphic") == "text"
            else None,
            visibility=[n.get(f) for f in ("hidden", "masked", "clip", "alpha")],
            interaction=[n.get(f) for f in ("interactive", "raycast")],
            appearance=n.get("sourceHash"),
        )
    return result


def identify(items, nodes):
    by_path = {(n["path"], str(n.get("fileID"))): n["_token"] for n in nodes}
    for i in items:
        for target, path, fid in (
            ("node", "path", "fileID"),
            ("peer", "other", "otherID"),
        ):
            if path in i:
                i.setdefault(
                    target,
                    by_path.get(
                        (i[path], str(i.get(fid))), key([i[path], i.get(fid)])[:24]
                    ),
                )
        i["issueId"] = key(
            [i.get(f) for f in ("node", "peer", "kind", "relation", "assertion")]
        )[:24]


def sample(row, size, nodes, items, signature, outputs, layout, comparable):
    scope = {
        field: row.get(field)
        for field in ("projectId", "host", "case", "state", "locale")
    }
    scope["size"] = size
    # Checking geometry alone cannot replace an approved full observation.
    scope["geometryOnly"] = bool(row.get("geometryOnly"))
    conditions = dict(
        environment=row.get("conditions"), checks=signature, layout=layout
    )
    return key(scope), dict(
        scope=scope,
        runId=row.get("runId"),
        conditions=conditions,
        fingerprint=key(conditions),
        nodes=nodes,
        issues=items,
        pixels=outputs[0],
        comparisons=comparable,
    )


def _unavailable(item, frame):
    if frame.get("unknown"):
        return True
    if item.get("basis") == "comparison":
        return any(
            item[k] not in frame.get("compared", ())
            for k in ("node", "peer")
            if k in item
        )
    kind = item["kind"]
    axis = (
        "content"
        if kind in ("text-width", "text-overflow", "small-text", "missing-glyph")
        else "interaction"
        if kind
        in ("event-interception", "control-overlap", "touch-size", "touch-spacing")
        else "appearance"
        if kind in ("texture-unresolved", "image-stretch", "text-obscured")
        else "geometry"
    )
    return axis in frame.get("unavailable", {})


def _difference(old, now, delta, visual):
    previous = {i["issueId"]: i for i in old["issues"]}
    current = {i["issueId"]: i for i in now["issues"]}
    changed = [k for k, v in now["conditions"].items() if v != old["conditions"].get(k)]
    if changed:
        delta["rebaseline"].append(
            dict(
                scope=now["scope"],
                fields=changed,
                before=old["fingerprint"],
                after=now["fingerprint"],
            )
        )
    for ident, item in current.items():
        if changed:
            continue
        if ident not in previous:
            delta["added"].append(item)
        elif any(
            previous[ident].get(field) != item.get(field)
            for field in (
                "rect",
                "pixels",
                "priority",
                "fraction",
                "clip",
                "expected",
                "actual",
                "excess",
                "factor",
                *(("sha256",) if visual else ()),
            )
        ):
            delta["changed"].append(item)
    for ident, old_item in previous.items():
        if ident in current:
            continue
        item = {
            k: v for k, v in old_item.items() if k not in ("crop", "sha256", "cropBox")
        }
        matches = [now["nodes"].get(item[k]) for k in ("node", "peer") if k in item]
        if None in matches:
            status = "deleted"
        elif any(m["state"] == "ignored" for m in matches) or ident in now.get(
            "waived", []
        ):
            status = "ignored"
        elif any(m["state"] == "hidden" for m in matches):
            status = "hidden"
        elif (
            changed
            or _unavailable(item, now)
            or (old_item.get("basis") == "comparison" and not now["comparisons"])
        ):
            status = "unverified"
        else:
            status = "resolved"
        delta[status].append(item)
    if changed:
        return
    a, b = old["nodes"], now["nodes"]
    for token, node in b.items():
        if node["state"] == "ignored":
            continue
        axes = (
            ["inserted"]
            if token not in a
            else [
                k
                for k in AXES
                if (visual or k != "appearance") and a[token][k] != node[k]
            ]
        )
        if axes:
            delta["observations"].append(
                dict(scope=now["scope"], node=token, path=node["path"], axes=axes)
            )
    for token in sorted(a.keys() - b.keys()):
        delta["observations"].append(
            dict(
                scope=now["scope"], node=token, path=a[token]["path"], axes=["removed"]
            )
        )
    if visual and now["pixels"] is not None and old["pixels"] != now["pixels"]:
        delta["appearance"].append(now["scope"])


def compare(output, samples, mode="auto", visual=True):
    if mode not in ("auto", "compare"):
        raise ValueError("Invalid verification mode")
    store = _load(output / "baseline.json")
    approved = store["approved"]
    first = not approved
    delta = {
        field: []
        for field in (
            "added",
            "changed",
            "resolved",
            "ignored",
            "deleted",
            "hidden",
            "unverified",
            "rebaseline",
            "observations",
            "appearance",
            "untested",
            "newScopes",
        )
    }
    for token, frame in samples.items():
        if token in approved:
            _difference(approved[token], frame, delta, visual)
        else:
            delta["newScopes"].append(frame["scope"])
    for token in sorted(approved.keys() - samples.keys()):
        delta["untested"].append(approved[token]["scope"])
    store["latest"] = samples
    if not store["frozen"] and mode == "auto":
        approved.update({k: v for k, v in samples.items() if not v.get("unknown")})
    save_report(output / "changes.json", delta)
    _write(output, store)
    return dict(
        baseline=first,
        frozen=store["frozen"],
        newHigh=sum(i.get("priority") == "high" for i in delta["added"]),
        **{k: len(v) for k, v in delta.items()},
    )
