"""Dependency-free wheel backend for source checkouts and portable offline installs."""

import argparse
import ast
from base64 import urlsafe_b64encode
import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


HERE = Path(__file__).resolve().parent
# Legacy adapter implementations, local settings, fixture generators and docs
# are deliberately outside the portable runtime.
CORE = """viewportatlas project_rules output_retention compare_ui comparison_capture
unity_capture native_batch settings duo composition_plan frame_cache layout_rules""".split()
RESOURCES = """requirements.txt constraints-3.14.txt edit.cs.txt composition.cs.txt
selection.html.in adapters/__init__.py adapters/queue.py adapters/ugui/__init__.py
adapters/ugui/header.cs.txt adapters/ugui/setup.cs.txt adapters/ugui/scale.cs.txt""".split()
ORBIT = """suite.json Assets/Orbit.prefab Assets/Action.png Assets/Action.png.meta
Assets/Aster.png Assets/Aster.png.meta Assets/Emblem.png Assets/Emblem.png.meta""".split()


def _version():
    tree = ast.parse((HERE / "viewportatlas.py").read_bytes())
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and getattr(node.targets[0], "id", None) == "VERSION"
        ):
            value = ast.literal_eval(node.value)
            if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value):
                return value
    raise ValueError("Expected a semantic CLI version")


def _files(version, metadata):
    launcher = b"""from pathlib import Path
import subprocess
import sys


def main():
    source=Path(__file__).with_name("scripts")/"viewportatlas.py"
    return subprocess.call([sys.executable,"-B","-X","utf8",str(source),*sys.argv[1:]])
"""
    yield (
        "viewportatlas/__init__.py",
        launcher + f"\n__version__ = {version!r}\n".encode(),
    )
    yield "viewportatlas/__main__.py", b"from . import main\nraise SystemExit(main())\n"
    resources = set(RESOURCES) | {name + ".py" for name in CORE}
    for pattern in ("atlas_*.py", "offline_*.py"):
        resources.update(
            p.name for p in HERE.glob(pattern) if p != Path(__file__).resolve()
        )
    for name in sorted(resources):
        path = HERE / name
        if not path.resolve().is_relative_to(HERE) or path.is_symlink():
            raise ValueError("Invalid wheel input: " + name)
        yield "viewportatlas/scripts/" + name, path.read_bytes()
    settings = json.loads((HERE / "settings.json").read_bytes())
    public = {k: settings[k] for k in ("profile", "profiles", "reference")}
    yield "viewportatlas/scripts/settings.json", json.dumps(public).encode()
    for name in ORBIT:
        path = HERE / "examples/orbit" / name
        if not path.resolve().is_relative_to(HERE):
            raise ValueError("Example outside source tree")
        yield "viewportatlas/examples/orbit/" + name, path.read_bytes()
    requirements = (HERE / "requirements.txt").read_text("utf-8-sig").splitlines()
    details = [
        "Metadata-Version: 2.1",
        "Name: viewportatlas",
        "Version: " + version,
        "Summary: Offline Unity UI previews and layout verification",
        "Requires-Python: >=3.10",
        "License: MIT",
        *(
            "Requires-Dist: " + line
            for line in requirements
            if line and not line.startswith("#")
        ),
    ]
    yield metadata + "/METADATA", ("\n".join(details) + "\n\n").encode()
    yield metadata + "/LICENSE", (HERE / "LICENSE").read_bytes()
    yield (
        metadata + "/WHEEL",
        b"Wheel-Version: 1.0\nGenerator: viewportatlas\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    )
    yield (
        metadata + "/entry_points.txt",
        b"[console_scripts]\nviewportatlas = viewportatlas:main\nva = viewportatlas:main\n",
    )


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    version = _version()
    stem = "viewportatlas-" + version
    metadata = stem + ".dist-info"
    dest = Path(wheel_directory)
    dest.mkdir(parents=True, exist_ok=True)
    filename = stem + "-py3-none-any.whl"
    record = StringIO()
    writer = csv.writer(record, lineterminator="\n")
    with ZipFile(dest / filename, "x") as archive:
        for name, data in _files(version, metadata):
            archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
            checksum = urlsafe_b64encode(sha256(data).digest()).decode().rstrip("=")
            writer.writerow((name, "sha256=" + checksum, len(data)))
        name = metadata + "/RECORD"
        writer.writerow((name, "", ""))
        archive.writestr(
            ZipInfo(name), record.getvalue().encode(), compress_type=ZIP_DEFLATED
        )
    return filename


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    folder = parser.parse_args().output
    if any(
        p.name.casefold() in {"assets", "packages", "projectsettings", ".git"}
        for p in (folder.resolve(), *folder.resolve().parents)
    ):
        parser.error("Choose a build directory outside protected project paths")
    print(folder / build_wheel(folder))
