"""Shared adapter selection and isolated output workspaces."""

from pathlib import Path
from importlib import import_module
import hashlib
from duo import HERE, PROJECTS, ProjectContext, load


def assemble(name, scale=None):
    if name not in ("ugui", "libra"):
        raise ValueError("Unsupported adapter: " + str(name))
    folder = Path(__file__).parent / name
    code = (HERE / "edit.cs.txt").read_text(encoding="utf8")
    for part in ("header", "scale", "setup"):
        block = (
            scale
            if part == "scale" and scale
            else (folder / (part + ".cs.txt")).read_text(encoding="utf8")
        )
        code = code.replace("//" + part.upper(), block)
    for part in ("allocate", "release"):
        hook = folder / (part + ".cs.txt")
        code = code.replace(
            "//" + part.upper(),
            hook.read_text(encoding="utf8") if hook.exists() else "",
        )
    return code


def adapter_for(row):
    # Unlabelled rows were produced by the optional legacy adapter. New
    # workspaces select their adapter explicitly, including packaged installs.
    legacy = (Path(__file__).parent / "libra/projects.py").is_file()
    name = row.get("adapter", "libra" if legacy else "ugui")
    if name not in ("ugui", "libra"):
        raise ValueError("Unsupported adapter: " + name)
    return import_module("adapters." + name)


def workspace(args):
    adapter, output, rules, context = resolve_workspace(args)
    PROJECTS.replace(context)
    return adapter, output, rules


def resolve_workspace(args):
    """Return an isolated context for new callers without mutating PROJECTS."""
    root = Path(args.root).resolve() if args.root else None
    name = getattr(args, "adapter", None) or "ugui"
    if name == "auto":
        name = "ugui"
        if root and (Path(__file__).parent / "libra/projects.py").exists():
            from .libra.projects import PROJECTS as configured

            if root in configured.values():
                name = "libra"
    adapter = adapter_for({"adapter": name})
    if name == "libra":
        if args.config:
            raise ValueError("--config requires ugui")
        if root and root not in adapter.PROJECTS.values():
            raise ValueError(
                "Configure the project in ~/.viewportatlas/libra-projects.json or use --adapter ugui"
            )
        context = ProjectContext.from_projects(adapter.PROJECTS)
        rules = adapter.rules()
        if root and hasattr(args, "project"):
            args.project = next(k for k, v in adapter.PROJECTS.items() if v == root)
        return adapter, HERE, rules, context
    if (
        not root
        or not (root / "Assets").is_dir()
        or not (root / "ProjectSettings/ProjectVersion.txt").is_file()
    ):
        raise ValueError(
            "--root must point to a Unity project with Assets and ProjectSettings"
        )
    context = ProjectContext.from_projects({root.name: root})
    if hasattr(args, "project") and args.project and args.project != root.name:
        raise ValueError("--project must match the project folder name " + root.name)
    key = hashlib.sha256(str(root).encode()).hexdigest()[:16]
    out = HERE / "workspaces" / key
    config = load(Path(args.config)) if args.config else {}
    if not isinstance(config, dict) or any(
        not isinstance(config.get(field, {}), dict)
        for field in ("overrides", "defaults")
    ):
        raise ValueError("Expected UGUI config with defaults and overrides objects")
    for path, values in config.get("overrides", {}).items():
        if (
            not isinstance(values, dict)
            or not path.startswith(("Assets/", "Packages/"))
            or ".." in Path(path).parts
            or not path.endswith(".prefab")
            or not (root / path).resolve().is_relative_to(root)
        ):
            raise ValueError("Invalid UGUI override path or values: " + path)
    rules = adapter.rules(root, config)
    out.mkdir(parents=True, exist_ok=True)
    print("UGUI", root, "->", out)
    return adapter, out, rules, context
