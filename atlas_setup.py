"""Dependency-free startup checks and deterministic Unity discovery."""

import hashlib
import importlib
import json
import sys
from pathlib import Path

DEFAULT_SIZES = ["360x800", "800x360", "390x844", "844x390", "768x1024", "1024x768"]


def environment():
    versions = {}
    errors = []
    if sys.version_info < (3, 10):
        errors.append("Python >=3.10")
    for name, package, minimum in (
        ("PIL.Image", "Pillow", (10, 1)),
        ("yaml", "PyYAML", (6, 0)),
        ("numpy", "numpy", (1, 24)),
    ):
        try:
            version = importlib.import_module(name.split(".")[0]).__version__
            importlib.import_module(name)
            versions[package] = version
            if tuple(map(int, version.split(".")[:2])) < minimum:
                errors.append(package + " is outdated")
        except (ImportError, OSError, ValueError, AttributeError):
            errors.append(package)
    return dict(python=sys.version.split()[0], dependencies=versions, errors=errors)


def locate(path):
    path = path.resolve()
    for root in (path, *path.parents):
        if (root / "Assets").is_dir():
            return root
    raise ValueError("No Assets folder here or in ancestors. Specify --root")


def classify(file):
    import re

    flags = (
        b"RectTransform:",
        b"PrefabInstance:",
        b"CanvasRenderer:",
        b"m_Sprite:",
        b"m_Texture:",
        b"m_text:",
        b"m_Text:",
    )
    present = set()
    refs = set()
    tail = b""
    with file.open("rb") as stream:
        for block in iter(lambda: stream.read(131072), b""):
            data = tail + block
            if b"\0" in data:
                return "binary", set()
            if data.startswith(b"version https://git-lfs.github.com/spec/"):
                return "lfs", set()
            present.update(k for k in flags if k in data)
            refs.update(
                m.decode()
                for m in re.findall(rb"m_SourcePrefab:.*?guid:\s*([0-9a-f]{32})", data)
            )
            tail = data[-512:]
    if flags[1] in present:
        return "nested", refs
    if flags[0] not in present:
        return "non-ui", refs
    return ("ui" if len(present) > 1 else "empty"), refs


def _stamp(path):
    stat = path.stat()
    return [stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino]


def inventory(root, paths, previous, *, stats=None):
    """Reuse unchanged YAML and metadata, then reconnect all current owners."""
    import re
    from collections import defaultdict

    result = {}
    owners = defaultdict(list)
    reused = read_meta = 0
    for rel in paths:
        file = root / rel
        if not file.resolve().is_relative_to(root):
            raise ValueError("Prefab outside project")
        meta = file.with_name(file.name + ".meta")
        stamp = _stamp(file)
        old = previous.get(rel, {})
        if old.get("stamp") == stamp:
            kind, refs = old["kind"], old["refs"]
            reused += 1
        else:
            kind, refs = classify(file)
        meta_stamp = (
            _stamp(meta)
            if meta.is_file() and meta.resolve().is_relative_to(root)
            else None
        )
        guid = None
        if meta_stamp:
            if old.get("metaStamp") == meta_stamp and "guid" in old:
                guid = old["guid"]
            else:
                with meta.open("rb") as stream:
                    match = re.search(
                        rb"(?m)^guid:\s*([0-9a-f]{32})", stream.read(4096)
                    )
                guid = match[1].decode() if match else None
                read_meta += 1
        if guid:
            owners[guid].append(rel)
        result[rel] = dict(
            kind=kind,
            refs=sorted(refs),
            stamp=stamp,
            metaStamp=meta_stamp,
            guid=guid,
            hosts=[],
        )
    for host, entry in result.items():
        for guid in entry["refs"]:
            for path in owners.get(guid, ()):
                result[path]["hosts"].append(host)
    for entry in result.values():
        entry["suggested"] = entry["kind"] in ("ui", "nested") and not entry["hosts"]
        if len(owners.get(entry["guid"], ())) > 1:
            entry["ambiguous"] = True
    if stats is not None:
        stats.update(
            reused=reused,
            classified=len(result) - reused,
            metadataRead=read_meta,
            removed=len(previous.keys() - result.keys()),
            added=len(result.keys() - previous.keys()),
        )
    return result


def scan_inventory(root, output, match="", limit=None, full=False):
    from project_rules import load, save

    root = root.resolve()
    if not (root / "Assets").is_dir():
        raise ValueError("Missing Unity Assets folder")
    if limit is not None and not 1 <= limit <= 4096:
        raise ValueError("Expected --limit 1..4096 or omit for full list")
    paths = sorted(
        file.relative_to(root).as_posix()
        for name in ("Assets", "Packages")
        for file in (root / name).rglob("*")
        if file.suffix.lower() == ".prefab"
        and file.is_file()
        and file.resolve().is_relative_to(root / name)
    )
    cache = output / "discovery-index.json"
    prior = load(cache, {})
    identity = hashlib.sha256(str(root).encode()).hexdigest()
    old = (
        prior.get("items", {}) if not full and prior.get("project") == identity else {}
    )
    stats = {}
    items = inventory(root, paths, old, stats=stats)
    if old != items or not cache.exists() or full or prior.get("project") != identity:
        save(cache, dict(project=identity, items=items))
    scope = {}
    selected = truncated = 0
    for rel, item in items.items():
        if match.casefold() not in rel.casefold():
            continue
        reason = item["kind"]
        chosen = False
        if item["suggested"]:
            if limit is None or selected < limit:
                chosen = True
                selected += 1
                reason = "host"
            else:
                reason = "limit"
                truncated += 1
        elif item["hosts"]:
            reason = "mounted"
        scope[rel] = dict(item, selected=chosen, reason=reason)
    report = output / "prefabs.json"
    index = output / "inventory.json"
    save(report, list(scope))
    save(index, scope)
    return dict(
        count=len(scope),
        suggested=selected + truncated,
        selected=selected,
        truncated=truncated,
        excluded=len(items) - len(scope),
        inventory=str(index),
        report=str(report),
        **stats,
    )


def discover(root, match="", limit=100, *, audit=None):
    if not 1 <= limit <= 4096:
        raise ValueError("Use --limit 1..4096")
    cases = []
    fonts = []
    for name in ("Assets", "Packages"):
        base = root / name
        for file in sorted(base.rglob("*")):
            ext = file.suffix.lower()
            if ext not in (".prefab", ".ttf", ".otf", ".ttc"):
                continue
            if not file.is_file() or not file.resolve().is_relative_to(base):
                continue
            rel = file.relative_to(root).as_posix()
            if ext != ".prefab":
                fonts.append(rel)
            elif match.casefold() in rel.casefold():
                kind, refs = classify(file)
                if audit is not None:
                    audit[rel] = {
                        "kind": kind,
                        "references": len(refs),
                        "reason": kind
                        if kind not in ("ui", "nested")
                        else "limit"
                        if len(cases) >= limit
                        else "host",
                        "selected": kind in ("ui", "nested") and len(cases) < limit,
                    }
                if kind not in ("ui", "nested") or len(cases) >= limit:
                    continue
                slug = "".join(c if c.isalnum() else "_" for c in file.stem)[:45]
                cases.append(
                    dict(
                        id="ui_"
                        + slug
                        + "_"
                        + hashlib.sha256(rel.encode()).hexdigest()[:10],
                        host=rel,
                    )
                )
    if not cases:
        raise ValueError(
            "No matching text uGUI prefabs. Try another --match or supply --manifest"
        )
    return cases, fonts


def startup(argv):
    info = environment()
    if info["errors"] or (
        argv == ["doctor"] and not Path("viewportatlas.local.json").exists()
    ):
        if info["errors"]:
            info["requirements"] = str(Path(__file__).with_name("requirements.txt"))
        print(json.dumps(info))
        raise SystemExit(int(bool(info["errors"])))


def setup(argv):
    """Install dependencies only on explicit request, never into system Python."""
    import argparse
    import os
    import subprocess
    import venv

    parser = argparse.ArgumentParser(
        description="Install into a new isolated environment"
    )
    parser.add_argument("--venv", type=Path, default=Path(".viewportatlas-venv"))
    parser.add_argument("--wheelhouse", type=Path)
    parser.add_argument("--locked", action="store_true")
    args = parser.parse_args(argv)
    if args.locked and sys.version_info[:2] != (3, 14):
        parser.error("Reference lock requires Python 3.14")
    target = args.venv.resolve()
    if target.exists() or args.venv.is_symlink():
        parser.error("Choose a new virtual environment path")
    if any(
        p.name.casefold() in {"assets", "packages", "projectsettings", ".git"}
        for p in target.parents
    ):
        parser.error("Choose a directory outside project assets")
    cli = Path(__file__).resolve().with_name("viewportatlas.py")
    try:
        venv.create(target, with_pip=True)
        py = target / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        subprocess.run(
            [
                py,
                "-I",
                "-m",
                "pip",
                "install",
                "--quiet",
                *(
                    ["--no-index", "--find-links", args.wheelhouse.resolve()]
                    if args.wheelhouse
                    else []
                ),
                *(["-c", cli.with_name("constraints-3.14.txt")] if args.locked else []),
                "-r",
                cli.with_name("requirements.txt"),
            ],
            check=True,
            stdout=sys.stderr,
        )
        subprocess.run(
            [py, "-B", cli, "doctor"], cwd=target, check=True, stdout=sys.stderr
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        parser.exit(1, json.dumps({"error": str(exc), "venv": str(target)}) + "\n")
    launcher = py.with_name("viewportatlas.cmd" if os.name == "nt" else "viewportatlas")
    if os.name == "nt":
        launcher.write_text(
            '@echo off\n"%~dp0python.exe" -B "'
            + str(cli).replace("%", "%%")
            + '" %*\n',
            encoding="utf8",
        )
    else:
        import shlex

        launcher.write_text(
            "#!/bin/sh\nexec " + shlex.join([str(py), "-B", str(cli)]) + ' "$@"\n',
            encoding="utf8",
        )
        launcher.chmod(0o755)
    print(json.dumps(dict(python=str(py), cli=str(cli), launcher=str(launcher))))
