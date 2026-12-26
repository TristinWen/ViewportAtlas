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


def inventory(root, paths, previous):
    import re

    result = {}
    owners = {}
    for rel in paths:
        file = root / rel
        st = file.stat()
        meta = Path(str(file) + ".meta")
        stamp = [st.st_size, st.st_mtime_ns]
        old = previous.get(rel, {})
        if old.get("stamp") == stamp:
            kind, refs = old["kind"], old["refs"]
        else:
            kind, refs = classify(file)
        result[rel] = dict(kind=kind, refs=sorted(refs), stamp=stamp, hosts=[])
        if meta.is_file() and meta.resolve().is_relative_to(root):
            match = re.search(rb"(?m)^guid:\s*([0-9a-f]{32})", meta.read_bytes()[:4096])
            if match:
                owners[match[1].decode()] = rel
    for host, entry in result.items():
        for guid in entry["refs"]:
            if guid in owners:
                result[owners[guid]]["hosts"].append(host)
    for entry in result.values():
        entry["suggested"] = entry["kind"] in ("ui", "nested") and not entry["hosts"]
    return result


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
