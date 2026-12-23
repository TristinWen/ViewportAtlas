"""Project commands share one local configuration and a standard suite manifest."""

import argparse, json
from pathlib import Path
from atlas_suite import read, execute
from viewportatlas import size
from project_rules import save

COMMANDS = ("init", "doctor", "scan", "inspect", "preview", "check", "verify")


def validate(root, output, manifest):
    if not (root / "Assets").is_dir():
        raise ValueError("Missing Unity Assets folder")
    config = read(manifest)
    sizes = list(dict.fromkeys(config["sizes"]))
    for value in [*sizes, config.get("reference", "1125x2436")]:
        size(value)
    if not sizes or not config["cases"]:
        raise ValueError("Empty suite")
    names = set()
    for c in config["cases"]:
        name = c["id"].casefold()
        if name in names or not name.replace("-", "").replace("_", "").isalnum():
            raise ValueError("Invalid or duplicate id")
        names.add(name)
        path = (root / c["host"]).resolve()
        if (
            not path.is_file()
            or path.suffix != ".prefab"
            or not any(path.is_relative_to(root / d) for d in ("Assets", "Packages"))
        ):
            raise ValueError(f"Invalid host {name}")
        if isinstance(c.get("data"), str):
            read(manifest.parent / c["data"])
    return dict(cases=len(names), sizes=sizes, frames=len(names) * len(sizes))


def run(a):
    file = a.config.resolve()
    if a.command == "init":
        if file.exists():
            raise ValueError("Config already exists")
        config = dict(
            root=str(a.root.resolve()),
            output=str(a.output.resolve()),
            manifest=str(a.manifest.resolve()),
            checks={},
        )
    else:
        config = read(file)
    root, output, manifest = [
        (file.parent / config[k]).resolve() for k in ("root", "output", "manifest")
    ]
    for target in (file, output):
        if any(target.is_relative_to(root / d) for d in ("Assets", "Packages")):
            raise ValueError("Keep outputs and config outside project assets")
    summary = validate(root, output, manifest)
    if a.command == "init":
        save(file, config)
    if a.command in ("init", "doctor"):
        return dict(config=str(file), **summary)
    if a.command == "scan":
        paths = sorted(
            p.relative_to(root).as_posix()
            for d in ("Assets", "Packages")
            for p in (root / d).rglob("*.prefab")
            if a.match.casefold() in p.relative_to(root).as_posix().casefold()
            and p.resolve().is_relative_to(root / d)
        )
        report = output / "prefabs.json"
        save(report, paths)
        return dict(count=len(paths), report=str(report))
    if a.command == "inspect":
        if (
            a.case not in [c["id"] for c in read(manifest)["cases"]]
            or a.size not in summary["sizes"]
        ):
            raise ValueError("Unknown case or size")
        path = output / a.case / a.size / "offline.json"
        nodes = [
            n for n in read(path)["nodes"] if a.match.casefold() in n["path"].casefold()
        ]
        return dict(count=len(nodes), nodes=nodes[: a.limit], report=str(path))
    if a.command in ("check", "verify"):
        from atlas_checks import review

        stats = {}
        if a.command == "verify":
            result = execute(root, manifest, output, "offline", force=a.force)
            stats.update(
                rendered=result["offlineRendered"], renderSeconds=result["seconds"]
            )
        return dict(
            **stats,
            **review(
                output,
                config.get("checks", {}),
                a.command == "verify",
                getattr(a, "force", False),
            ),
        )
    return execute(root, manifest, output, a.backend, force=a.force)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for cmd in COMMANDS:
        p = sub.add_parser(cmd)
        p.add_argument("--config", type=Path, default=Path("viewportatlas.local.json"))
        if cmd == "init":
            for k in ("root", "manifest", "output"):
                p.add_argument("--" + k, type=Path, required=True)
        if cmd in ("scan", "inspect"):
            p.add_argument("--match", default="")
        if cmd == "inspect":
            p.add_argument("--case", required=True)
            p.add_argument("--size", required=True)
            p.add_argument("--limit", type=int, default=3)
        if cmd == "verify":
            p.add_argument("--force", action="store_true")
        if cmd == "preview":
            p.add_argument(
                "--backend", choices=("offline", "unity", "both"), default="offline"
            )
            p.add_argument("--force", action="store_true")
    try:
        print(json.dumps(run(parser.parse_args()), ensure_ascii=False))
    except Exception as e:
        parser.exit(1, json.dumps(dict(error=str(e)[:900])) + "\n")
