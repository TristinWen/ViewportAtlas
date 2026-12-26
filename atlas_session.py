"""Optional local JSONL bridge and bounded offline watch. One trusted config per process."""

import argparse, json, time, sys
from atlas_focus import encode, read
from frame_cache import key


def dispatch(config, request):
    from atlas_project import run

    options = dict(
        config=config,
        limit=3,
        offset=0,
        budget=None,
        match="",
        detail="focus",
        force=False,
        delta=False,
        history=False,
    )
    allowed = {
        "status": set(),
        "plan": set(),
        "costs": set(),
        "focus": {
            "id",
            "priority",
            "delta",
            "detail",
            "evidence",
            "max_pixels",
            "max_images",
            "dictionary",
        },
        "verify": {
            "delta",
            "detail",
            "compare_only",
            "evidence",
            "max_pixels",
            "max_images",
            "dictionary",
        },
        "inspect": {"case", "size", "match", "node_id", "fields", "relation"},
    }
    cmd = request.get("command")
    if cmd not in allowed or set(request) - allowed[cmd] - {
        "command",
        "offset",
        "limit",
        "budget",
        "geometry_only",
    }:
        raise ValueError("Expected a supported offline request")
    return run(argparse.Namespace(**dict(options, **request)))


def serve(config, reader=None, writer=None):
    reader = reader or sys.stdin
    writer = writer or sys.stdout
    for line in reader:
        try:
            if len(line) > 16384:
                raise ValueError("Request too large")
            data = json.loads(line)
            if not isinstance(data, dict):
                raise ValueError("Expected object")
            result = dispatch(config, data)
        except Exception as e:
            result = dict(error=str(e)[:400])
        print(encode(result), file=writer, flush=True)


def signature(file):
    cfg = read(file)
    root = (file.parent / cfg["root"]).resolve()
    manifest = (file.parent / cfg["manifest"]).resolve()
    paths = [
        manifest,
        file,
        *[
            (manifest.parent / c["data"]).resolve()
            for c in read(manifest)["cases"]
            if isinstance(c.get("data"), str)
        ],
    ]
    from project_rules import ProjectRules

    home = ProjectRules(root).home
    for base in [root / d for d in ("Assets", "Packages", "ProjectSettings")] + [home]:
        if base.is_dir() and base.resolve() == base:
            paths.extend(
                p
                for p in base.rglob("*")
                if p.is_file()
                and p.resolve().is_relative_to(base)
                and (base != home or p.name not in ("assets.json", "previous.json"))
            )
    return key(
        [
            (str(p), st.st_mtime_ns, st.st_size)
            for p in sorted(paths)
            for st in [p.stat()]
        ]
    )


def watch(args):
    file = args.config.resolve()
    if not 0.2 <= args.interval <= 3600 or args.runs < 0:
        raise ValueError("Invalid watch limits")
    known = None
    last = None
    attempts = 0
    while not args.runs or attempts < args.runs:
        sig = signature(file)
        if sig != known:
            time.sleep(min(0.3, args.interval))
            if sig != signature(file):
                continue
            try:
                result = dispatch(
                    file, dict(command="verify", detail="summary", compare_only=True)
                )
            except Exception as e:
                result = dict(error=str(e)[:400])
            if signature(file) != sig:
                continue
            attempts += 1
            known = sig
            state = key({k: v for k, v in result.items() if k != "run"})
            if state != last:
                print(encode(result), flush=True)
            last = state
        if not args.runs or attempts < args.runs:
            time.sleep(args.interval)
