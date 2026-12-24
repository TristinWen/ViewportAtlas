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


def discover(root, match="", limit=100):
    if not 1 <= limit <= 1000:
        raise ValueError("Use --limit 1..1000")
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
            elif len(cases) < limit and match.casefold() in rel.casefold():
                with file.open("rb") as stream:
                    header = stream.read(262144)
                    if b"RectTransform:" not in header:
                        continue
                    # A script-only container needs explicit composition.
                    if len(header) < 262144 and not any(
                        tag in header
                        for tag in (
                            b"CanvasRenderer:",
                            b"PrefabInstance:",
                            b"m_Sprite:",
                            b"m_Texture:",
                            b"m_text:",
                            b"m_Text:",
                        )
                    ):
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
    args = parser.parse_args(argv)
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
    print(json.dumps(dict(python=str(py), cli=str(cli))))
