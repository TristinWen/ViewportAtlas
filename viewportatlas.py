"""Single and batch preview CLI. Offline mode never imports the Unity bridge."""

import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

VERSION = "2.0.0"
if __name__ == "__main__" and sys.argv[1:] == ["--version"]:
    print(VERSION)
    raise SystemExit(0)
if __name__ == "__main__" and sys.argv[1:2] == ["setup"]:
    from atlas_setup import setup

    setup(sys.argv[2:])
    raise SystemExit(0)
if __name__ == "__main__" and sys.argv[1:2] == ["doctor"]:
    from atlas_setup import startup

    startup(sys.argv[1:])
from PIL import Image
from atlas_quality import confidence


def size(value):
    w, h = map(int, value.lower().split("x"))
    if min(w, h) < 1 or max(w, h) > 16384 or w * h > 32000000:
        raise ValueError("Invalid size")
    return w, h


def run(args, index=None):
    if args.command == "capture" and (
        args.data or args.font or args.reference or args.match
    ):
        raise ValueError("Offline preview options require render")
    root = args.root.resolve()

    def allowed(path):
        return path.is_relative_to(root / "Assets") or (
            args.command in ("render", "batch")
            and path.is_relative_to(root / "Packages")
        )

    if args.profile:
        config = json.loads(args.config.read_text(encoding="utf-8-sig"))
        screens = config["profiles"].get(args.profile)
        if not screens:
            raise ValueError("Unknown or empty screen profile")
        args.size = [size(f"{w}x{h}") for _, w, h, _ in screens]
        if args.command in ("render", "batch") and not args.reference:
            args.reference = size("x".join(map(str, config["reference"])))
            args.expand = True
    if args.expand and not args.reference:
        raise ValueError("Expand requires a reference size")
    from atlas_guard import protect, budget

    protect(root, args.output)
    budget(1, args.size)
    if args.command == "batch":
        from offline_assets import AssetIndex

        hosts = (root / args.host).resolve()
        if not hosts.is_dir() or not allowed(hosts):
            raise ValueError("Expected a folder under Assets or Packages")
        targets = sorted(hosts.rglob("*.prefab"))
        if not targets:
            raise ValueError("No prefab files")
        budget(len(targets), args.size)
        index = AssetIndex(root)
        for target in targets:
            output = args.output / target.relative_to(hosts).with_suffix("")
            if len(set(args.size)) == 1:
                output = (
                    output.with_suffix(".png")
                    if not output.suffix
                    else output.parent / (output.name + ".png")
                )
            sub = argparse.Namespace(**vars(args))
            sub.command = "render"
            sub.host = str(target)
            if not output.resolve().is_relative_to(args.output.resolve()):
                raise ValueError("Batch output escapes destination")
            sub.output = output
            sub.profile = None
            try:
                for row in run(sub, index):
                    row["host"] = str(target.relative_to(root))
                    row["nodeCount"] = len(row.pop("nodes"))
                    yield row
            except Exception as exc:
                yield {"host": str(target.relative_to(root)), "error": str(exc)}
        return
    prefab = (root / args.host).resolve()
    if not allowed(prefab) or prefab.suffix != ".prefab" or not prefab.is_file():
        raise ValueError(
            "Expected a .prefab under Assets (offline also supports Packages)"
        )
    sizes = list(dict.fromkeys(args.size))
    outputs = [
        args.output if len(sizes) == 1 else args.output / f"{prefab.stem}-{w}x{h}.png"
        for w, h in sizes
    ]
    if any(p.suffix.lower() != ".png" for p in outputs):
        raise ValueError("Use a PNG path for one size, a directory for multiple sizes")
    for output in outputs:
        protect(root, output)
        if output.exists() and any(
            output.resolve().is_relative_to(root / folder)
            for folder in ("Assets", "Packages")
        ):
            raise ValueError("Refusing to overwrite project assets")
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        if args.command == "capture":
            from unity_capture import execute, wait_editor
            from duo import ProjectContext
            from settings import read_profile

            profile = read_profile(
                args.profile,
                file=args.config if args.profile else None,
                include_guide=False,
            )
            key = str(root)
            context = ProjectContext.from_projects({key: root}, profile)
            error = wait_editor(key, context=context)
            if error:
                raise RuntimeError(error)
            execute(
                dict(
                    project=key,
                    adapter="ugui",
                    prefab=prefab.relative_to(root).as_posix(),
                    options={"fillRoot": args.fill_root},
                ),
                folder,
                sizes,
                context=context,
            )
        else:
            from offline_ui import Preview

            preview = Preview(root, prefab, args.font, index=index)
            if args.data:
                preview.configure(json.loads(args.data.read_text("utf-8-sig")))
        for i, ((w, h), path) in enumerate(zip(sizes, outputs)):
            warnings, nodes = [], []
            if args.command == "render":
                reference, match = args.reference, args.match
                if args.expand:
                    if w >= h:
                        reference = reference[::-1]
                    match = int(h / reference[1] < w / reference[0])
                image, warnings, nodes = preview.draw(
                    w, h, args.fill_root, reference, match
                )
            else:
                image = Image.open(folder / f"{i}.png")
            with image:
                if args.command == "capture" and all(
                    a == b for a, b in image.convert("RGB").getextrema()
                ):
                    warnings.append(
                        "Uniform capture. Check root position or try --fill-root."
                    )
                if image.size != (w, h):
                    raise ValueError("Unexpected screenshot size")
                path.parent.mkdir(parents=True, exist_ok=True)
                image.save(path, "PNG")
            yield (
                dict(
                    source="offline-estimate" if args.command == "render" else "unity",
                    width=w,
                    height=h,
                    path=str(path),
                    warnings=warnings,
                    nodes=nodes,
                    **(
                        dict(quality=confidence(nodes, warnings))
                        if args.command == "render"
                        else {}
                    ),
                )
            )


def compact_results(rows, report):
    """Summarize repeated warnings while keeping full evidence off stdout."""
    from collections import Counter
    import re

    counts = Counter()
    pending = set()
    examples = {}
    for row in rows:
        for warning in row.get("warnings", []):
            if ": review layout candidate " in warning:
                pending.add(warning.split(": review layout candidate ", 1)[1])
            category = warning.rsplit(": ", 1)[-1]
            category = re.sub(
                r"unhandled script [0-9a-f]{32}", "unhandled script", category
            )
            counts[category] += 1
            examples.setdefault(category, warning[:240])
    failures = [r for r in rows if "error" in r]
    return dict(
        rendered=len(rows) - len(failures),
        failed=len(failures),
        firstError=failures[0] if failures else None,
        nodes=sum(r.get("nodeCount", len(r.get("nodes", []))) for r in rows),
        warningCount=sum(counts.values()),
        warningKinds=len(counts),
        layoutCandidates=len(pending),
        firstCandidates=sorted(pending)[:3],
        warnings=[dict(count=n, example=examples[k]) for k, n in counts.most_common(5)],
        report=str(report),
    )


if __name__ == "__main__":
    from atlas_project import COMMANDS, main as project_main

    if len(sys.argv) > 1 and sys.argv[1] in COMMANDS:
        project_main()
        raise SystemExit(0)
    if sys.argv[1:2] == ["suite"]:
        from atlas_suite import main

        del sys.argv[1]
        main()
        raise SystemExit(0)
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Other commands (use COMMAND --help): setup, suite, "
        + ", ".join(COMMANDS),
    )
    parser.add_argument("command", choices=["capture", "render", "batch"])
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--host", required=True)
    screens = parser.add_mutually_exclusive_group(required=True)
    screens.add_argument("--size", action="append", type=size)
    screens.add_argument("--profile")
    parser.add_argument(
        "--config", type=Path, default=Path(__file__).with_name("settings.json")
    )
    parser.add_argument(
        "--expand",
        action="store_true",
        help="Expand the reference area and swap for landscape",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--fill-root", action="store_true")
    parser.add_argument("--font", help="Offline substitute TTF, TTC or OTF file")
    parser.add_argument("--data", type=Path, help="Offline node and list overrides")
    parser.add_argument("--reference", type=size, help="External canvas reference size")
    parser.add_argument(
        "--match", type=float, default=0, help="Width (0) to height (1)"
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--summary",
        type=Path,
        metavar="REPORT.json",
        help="Write complete CLI results to a file and print compact JSON",
    )
    args = parser.parse_args()
    try:
        if args.summary:
            from atlas_guard import protect

            report = protect(args.root, args.summary)
            if (
                report.suffix.lower() != ".json"
                or any(
                    report.is_relative_to(args.root.resolve() / k)
                    for k in ("Assets", "Packages")
                )
                or report in [p.resolve() for p in (args.data, args.config) if p]
            ):
                raise ValueError(
                    "Choose a separate .json report outside project assets and inputs"
                )
        results = list(run(args))
        if (
            results
            and args.output.is_dir()
            and not any("error" in row for row in results)
        ):
            from output_retention import retain

            retain(args.output, "preview", (row["path"] for row in results))
        if args.summary:
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text(json.dumps(results, ensure_ascii=False), encoding="utf8")
    except Exception as exc:
        print(
            json.dumps({"error": str(exc)}) if args.json or args.summary else str(exc),
            file=sys.stderr,
        )
        sys.exit(1)
    if args.summary:
        print(json.dumps(compact_results(results, report)))
    elif args.json:
        print(json.dumps(results))
    else:
        for result in results:
            if "error" in result:
                print(result["host"], result["error"], file=sys.stderr)
                continue
            print(result["source"], result["path"])
            for warning in result["warnings"]:
                print(warning, file=sys.stderr)

    if any("error" in r for r in results):
        sys.exit(1)
