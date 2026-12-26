"""Project commands share one local configuration and a standard suite manifest."""

import argparse, json
from pathlib import Path
from atlas_suite import read, execute
from atlas_inputs import freshness, load_manifest
from viewportatlas import size
from project_rules import save
from atlas_setup import environment, locate, discover, DEFAULT_SIZES

COMMANDS = (
    "demo",
    "init",
    "doctor",
    "scan",
    "snapshot",
    "migrate",
    "inspect",
    "preview",
    "check",
    "verify",
    "benchmark",
    "baseline",
    "status",
    "focus",
    "costs",
    "handoff",
    "compare",
    "feedback",
    "plan",
    "trial",
    "breakpoint",
    "sample",
    "impact",
    "matrix",
    "watch",
    "serve",
)


def validate(root, output, manifest):
    if not (root / "Assets").is_dir():
        raise ValueError("Missing Unity Assets folder")
    config = load_manifest(manifest, root)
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
    # Lock across validation, review, report publication and baseline promotion.
    if a.command in (
        "verify",
        "check",
        "baseline",
        "feedback",
        "compare",
        "focus",
        "inspect",
        "status",
    ):
        from atlas_guard import protected_output
        from atlas_transaction import exclusive

        cfg = a.config.resolve()
        config = read(cfg)
        root = (cfg.parent / config["root"]).resolve()
        output = cfg.parent / config["output"]
        if getattr(a, "geometry_only", False):
            output = output / ".layout"
        if not (root / "Assets").is_dir():
            raise ValueError("Missing Unity Assets folder")
        with protected_output(root, output, exclusive):
            return _run(a)
    return _run(a)


def _run(a):
    file = a.config.resolve()
    if a.command == "demo":
        from atlas_checks import review

        here = Path(__file__).resolve().parent
        root = next(
            p / "examples/orbit"
            for p in (here, here.parent)
            if (p / "examples/orbit/suite.json").is_file()
        )
        output = a.output.resolve()
        if output.is_relative_to(root):
            raise ValueError("Use a separate demo workspace")
        marker = output / ".orbit-demo.json"
        if output.is_dir() and any(output.iterdir()) and not marker.is_file():
            raise ValueError("Choose an empty demo directory")
        from atlas_guard import protect

        protect(root, output, tree=True)
        save(marker, {"demo": "orbit"})
        if getattr(a, "repair", False):
            from atlas_demo import repair_demo

            return repair_demo(root, output)
        stats = execute(root, root / "suite.json", output, "offline")
        return dict(rendered=stats["offlineRendered"], **review(output, {}, True))
    from atlas_guard import protect, budget

    discovery = None
    if a.command == "init":
        if file.exists():
            raise ValueError("Config already exists")
        a.root = locate(a.root)
        protect(a.root, file)
        protect(a.root, a.output, tree=True)
        if a.manifest is None:
            sizes = a.size or DEFAULT_SIZES
            for value in sizes:
                size(value)
            a.manifest = file.with_suffix(".suite.json")
            if a.manifest.exists() or a.manifest == file:
                raise ValueError("Choose a fresh config and suite path")
            protect(a.root, a.manifest)
            for target in (file, a.manifest.resolve(), a.output.resolve()):
                if any(
                    target.is_relative_to(a.root / k)
                    for k in ("Assets", "Packages", "ProjectSettings")
                ):
                    raise ValueError("Keep generated files outside project assets")
            discovery = {}
            cases, fonts = discover(a.root, a.match, a.limit, audit=discovery)
            budget(len(cases), list(map(size, dict.fromkeys(sizes))))
            save(
                a.manifest,
                dict(sizes=sizes, cases=cases, fonts=fonts, discovery=discovery),
            )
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
    if getattr(a, "geometry_only", False):
        output = output / ".layout"
    protect(root, file)
    protect(root, output, tree=a.command in ("check", "scan"))
    for target in (file, output):
        if any(target.is_relative_to(root / d) for d in ("Assets", "Packages")):
            raise ValueError("Keep outputs and config outside project assets")
    if a.command == "scan":
        from atlas_setup import scan_inventory

        return scan_inventory(
            root, output, a.match, getattr(a, "limit", None), getattr(a, "full", False)
        )
    summary = validate(root, output, manifest)
    if a.command == "init":
        save(file, config)
        if discovery is not None:
            summary.update(
                discovered=len(discovery),
                truncated=sum(row["reason"] == "limit" for row in discovery.values()),
            )
    if a.command in ("init", "doctor"):
        return dict(
            config=str(file), manifest=str(manifest), **environment(), **summary
        )
    if a.command in ("trial", "breakpoint", "sample", "impact", "matrix"):
        from atlas_experiments import run as experiment

        protect(root, output, tree=True)
        return experiment(a, root, manifest, output, config.get("checks", {}))
    if a.command == "migrate":
        from atlas_migrate import run as migrate

        return migrate(a, root, load_manifest(manifest, root))
    if a.command == "snapshot":
        from atlas_snapshot import run as snapshot

        return snapshot(a, root, load_manifest(manifest, root))
    if a.command == "plan":
        suite = load_manifest(manifest, root)
        budget(summary["cases"], list(map(size, summary["sizes"])))
        return dict(
            schemaVersion=2,
            backend="offline",
            output=str(output),
            **summary,
            reference=suite.get("reference", "1125x2436"),
            source="manifest" if "reference" in suite else "default",
            profiles=suite.get("profile"),
            hosts=[c["id"] for c in suite["cases"]],
        )
    if a.command == "costs":
        from atlas_focus import costs

        return costs(output, getattr(a, "events", None))
    if a.command == "handoff":
        info = (
            read(output / "review-run.json")
            if (output / "review-run.json").exists()
            else {}
        )
        previous = info.get("stats", {})
        state = freshness(root, manifest, output)
        needs = state.get("stale") or state.get("runId") != info.get("runId")
        return dict(
            config=str(file),
            state=state,
            latest=info.get("runId"),
            scope=summary,
            counts={
                k: previous.get(k)
                for k in (
                    "added",
                    "resolved",
                    "untested",
                    "unknown",
                    "changed",
                    "newHigh",
                )
            },
            next=[
                "verify" if needs else "focus",
                "--config",
                str(file),
                "--detail",
                "focus",
            ],
            evidence=str(output),
        )
    if a.command == "benchmark":
        from atlas_benchmark import measure

        return measure(
            root,
            manifest,
            config.get("checks", {}),
            getattr(a, "repeat", 1),
            getattr(a, "extended", False),
        )
    if a.command in ("inspect", "check", "status", "focus", "compare") or (
        a.command == "baseline" and a.action == "accept"
    ):
        state = freshness(
            root,
            manifest,
            output,
            case=getattr(a, "case", None),
            size=getattr(a, "size", None),
        )
        if a.command == "status":
            return state
        if state["stale"] and not getattr(a, "history", False):
            raise ValueError("Stale preview. Run verify. " + str(state["reason"]))
    if a.command == "feedback":
        import atlas_feedback

        protect(root, output, tree=True)
        if a.destination:
            protect(root, a.destination)
        return atlas_feedback.run(
            output,
            a.action,
            **{
                k: getattr(a, k, None)
                for k in (
                    "group",
                    "mask_file",
                    "verdict",
                    "reason",
                    "case",
                    "size",
                    "kind",
                    "node",
                    "holdout",
                    "destination",
                    "images",
                    "redaction",
                )
            },
        )
    if a.command == "compare":
        from atlas_reference import compare_saved

        protect(root, output, tree=True)
        result = compare_saved(root, output, a.reference_dir)
        if result["unknown"] or result["nativeOnly"]:
            a.blocked = ["incomparable"]
        return result
    if a.command == "baseline":
        from atlas_baseline import manage

        if (
            a.action == "accept"
            and read(output / "review-run.json")["runId"] != state["runId"]
        ):
            raise ValueError("Run verify on this preview before accepting")

        return manage(output, a.action)
    if a.command == "inspect":
        if (
            a.case not in [c["id"] for c in load_manifest(manifest, root)["cases"]]
            or a.size not in summary["sizes"]
        ):
            raise ValueError("Unknown case or size")
        if getattr(a, "stages", False):
            from atlas_stages import inspect_stages

            return inspect_stages(output, a, state, root)
        from atlas_focus import inspect_nodes

        return inspect_nodes(output, a, state, root)
    if a.command == "focus":
        from atlas_focus import focus

        return focus(output, a)
    if a.command in ("check", "verify"):
        from atlas_checks import review

        stats = {}
        from atlas_checks import ReviewFrames

        trusted = ReviewFrames()
        if a.command == "verify":
            result = execute(
                root,
                manifest,
                output,
                "offline",
                force=a.force,
                trusted=trusted,
                locked=True,
                geometry=getattr(a, "geometry_only", False),
                trace=getattr(a, "trace", False),
                workers=getattr(a, "workers", 2),
            )
            stats.update(
                rendered=result["offlineRendered"],
                geometryOnly=getattr(a, "geometry_only", False),
                renderSeconds=result["seconds"],
                reviewFrames=result["reviewFrames"],
            )
        from time import perf_counter
        from atlas_io import counters, delta

        io_before = counters()
        review_start = perf_counter()
        answer = dict(
            **stats,
            **review(
                output,
                config.get("checks", {}),
                a.command == "verify",
                getattr(a, "force", False),
                trusted=trusted,
                mode="compare" if getattr(a, "compare_only", False) else "auto",
            ),
        )
        if a.command == "verify":
            finished = perf_counter()
            rows = read(output / "suite.json")
            save(output / "review-run.json", dict(runId=rows[0]["runId"], stats=answer))
            perf = read(output / "performance.json")
            perf["stageSeconds"].update(
                checksAndEvidence=round(finished - review_start, 6),
                summary=round(perf_counter() - finished, 6),
            )
            perf["reviewIO"] = delta(io_before)
            save(output / "performance.json", perf)
            policy = getattr(a, "fail_on", None)
            if policy:
                blocked = []
                for name in policy:
                    if name == "high" and answer["priority"].get("high"):
                        blocked.append(name)
                    if name == "new" and (
                        answer.get("newHigh")
                        or answer.get("baseline")
                        or answer.get("newScopes")
                    ):
                        blocked.append(name)
                    if name == "unknown" and (
                        answer.get("unknown")
                        or answer.get("unverified")
                        or answer.get("rebaseline")
                        or answer.get("untested")
                    ):
                        blocked.append(name)
                a.blocked = blocked
            if getattr(a, "detail", None):
                from atlas_focus import focus

                answer = focus(output, a, answer)
        return answer
    return execute(
        root,
        manifest,
        output,
        a.backend,
        force=a.force,
        trace=a.trace,
        workers=a.workers,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for cmd in COMMANDS:
        p = sub.add_parser(cmd)
        p.add_argument("--config", type=Path, default=Path("viewportatlas.local.json"))
        if cmd in (
            "inspect",
            "status",
            "verify",
            "check",
            "focus",
            "baseline",
            "costs",
        ):
            p.add_argument("--geometry-only", action="store_true")
        if cmd in ("preview", "verify"):
            p.add_argument("--workers", type=int, default=2)
            p.add_argument("--trace", action="store_true")
        if cmd in ("trial", "breakpoint"):
            p.add_argument("--case", required=True)
            p.add_argument("--geometry-only", action="store_true")
        if cmd in ("trial", "matrix"):
            p.add_argument("--options", type=Path, required=True)
        if cmd in ("impact", "sample"):
            p.add_argument("--all", dest="all_frames", action="store_true")
        if cmd == "impact":
            p.add_argument("--verify", action="store_true")
            p.add_argument("--changed", action="append")
            p.add_argument("--since", default="HEAD")
        if cmd == "sample":
            p.add_argument("--capture", action="store_true")
            p.add_argument("--calibrate-every", type=int, default=10)
            p.add_argument("--limit", type=int, default=3)
        if cmd == "breakpoint":
            p.add_argument("--match", default="")
            p.add_argument("--kind", required=True)
            axis = p.add_mutually_exclusive_group(required=True)
            axis.add_argument("--width", nargs=2, type=int)
            axis.add_argument(
                "--options",
                type=Path,
                help="Text or item-count breakpoint specification",
            )
            p.add_argument("--height", type=int)
            p.add_argument("--samples", type=int, default=12)
        if cmd == "compare":
            p.add_argument("--reference-dir", type=Path, required=True)
        if cmd == "feedback":
            p.add_argument(
                "action",
                choices=[
                    "label",
                    "score",
                    "export",
                    "package",
                    "fixture",
                    "replay",
                    "blind",
                    "grade",
                ],
            )
            for field in (
                "group",
                "verdict",
                "reason",
                "case",
                "size",
                "kind",
                "node",
                "holdout",
            ):
                p.add_argument("--" + field)
            p.add_argument(
                "--redaction", choices=["geometry", "lengths"], default="geometry"
            )
            p.add_argument("--destination", type=Path)
            p.add_argument("--mask-file", type=Path)
            p.add_argument("--images", action="store_true")
        if cmd == "watch":
            p.add_argument("--interval", type=float, default=2)
            p.add_argument("--runs", type=int, default=0)
        if cmd == "benchmark":
            p.add_argument("--repeat", type=int, default=1)
            p.add_argument("--extended", action="store_true")
        if cmd == "costs":
            p.add_argument("--events", type=Path)
        if cmd == "demo":
            p.add_argument("--repair", action="store_true")
            p.add_argument("--output", type=Path, default=Path("orbit-preview"))
        if cmd == "init":
            p.add_argument("--root", type=Path, default=Path.cwd())
            p.add_argument("--manifest", type=Path)
            p.add_argument("--output", type=Path, default=Path("viewportatlas-output"))
            p.add_argument("--match", default="")
            p.add_argument("--limit", type=int, default=100)
            p.add_argument("--size", action="append")
        if cmd in ("snapshot", "migrate"):
            p.add_argument("--source", type=Path, required=True)
            if cmd == "snapshot":
                p.add_argument("--map", type=Path, required=True)
            p.add_argument("--case", required=True)
            p.add_argument("--name", required=True)
            p.add_argument("--apply", action="store_true")
        if cmd == "scan":
            p.add_argument("--limit", type=int)
            p.add_argument(
                "--full",
                action="store_true",
                help="Reclassify every prefab and metadata file",
            )
        if cmd in ("scan", "inspect"):
            p.add_argument("--match", default="")
        if cmd in ("verify", "focus", "inspect"):
            p.add_argument("--limit", type=int, default=3)
            p.add_argument("--offset", type=int, default=0)
            p.add_argument(
                "--budget",
                type=int,
                help="Conservative text budget using UTF-8 bytes as an upper bound",
            )
        if cmd in ("focus", "verify"):
            p.add_argument(
                "--detail",
                choices=["summary", "focus", "full"],
                default="focus" if cmd == "focus" else None,
            )
            p.add_argument("--delta", action="store_true")
            p.add_argument("--dictionary", action="store_true")
            p.add_argument("--priority", choices=["high", "medium", "review"])
            p.add_argument("--id")
            p.add_argument("--evidence", action="store_true")
            p.add_argument("--max-pixels", type=int, default=12000000)
            p.add_argument("--max-images", type=int, default=3)
        if cmd == "inspect":
            p.add_argument("--node-id")
            p.add_argument("--stages", action="store_true")
            p.add_argument("--fields")
            p.add_argument(
                "--relation",
                choices=["self", "parent", "ancestors", "siblings", "descendants"],
                default="self",
            )
            p.add_argument("--history", action="store_true")
            p.add_argument("--case", required=True)
            p.add_argument("--size", required=True)

        if cmd == "baseline":
            p.add_argument(
                "action", choices=["status", "freeze", "accept", "unfreeze", "reset"]
            )
        if cmd == "verify":
            p.add_argument("--compare-only", action="store_true")
            p.add_argument(
                "--fail-on", choices=["new", "high", "unknown"], action="append"
            )
            p.add_argument("--force", action="store_true")
        if cmd == "preview":
            p.add_argument(
                "--backend", choices=("offline", "unity", "both"), default="offline"
            )
            p.add_argument("--force", action="store_true")
    try:
        from atlas_focus import encode

        args = parser.parse_args()
        if getattr(args, "dictionary", False) and not args.detail:
            args.detail = "focus"
        if args.command == "breakpoint" and (args.width is None) != (
            args.height is None
        ):
            raise ValueError(
                "Pass either --width LOW HIGH with --height H or --options FILE"
            )
        if args.command in ("serve", "watch"):
            import atlas_session

            if args.command == "watch":
                return atlas_session.watch(args)
            return atlas_session.serve(args.config.resolve())
        if getattr(args, "fail_on", None):
            args.compare_only = True
        if (
            getattr(args, "budget", None) is not None
            or getattr(args, "evidence", False)
        ) and not getattr(args, "detail", None):
            args.detail = "focus"
        answer = run(args)
        if getattr(args, "blocked", None):
            answer["blocked"] = args.blocked
        if isinstance(answer, dict):
            answer.setdefault("schemaVersion", 2)
        print(encode(answer))
        if getattr(args, "blocked", None):
            raise SystemExit(2)
    except Exception as e:
        parser.exit(
            1,
            json.dumps(dict(schemaVersion=2, error=str(e)[:900], code=type(e).__name__))
            + "\n",
        )
