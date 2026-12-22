"""Single-prefab CLI. Offline mode never imports the Unity bridge."""

import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from PIL import Image


def size(value):
    w, h = map(int, value.lower().split("x"))
    if min(w, h) < 1 or max(w, h) > 16384 or w * h > 32000000:
        raise ValueError("Invalid size")
    return w, h


def run(args):
    if args.command == "capture" and (
        args.data or args.font or args.reference or args.match
    ):
        raise ValueError("Offline preview options require render")
    root = args.root.resolve()
    prefab = (root / args.host).resolve()
    if (
        not prefab.is_relative_to(root / "Assets")
        or prefab.suffix != ".prefab"
        or not prefab.is_file()
    ):
        raise ValueError("Expected a .prefab under Assets")
    sizes = list(dict.fromkeys(args.size))
    outputs = [
        args.output if len(sizes) == 1 else args.output / f"{prefab.stem}-{w}x{h}.png"
        for w, h in sizes
    ]
    if any(p.suffix.lower() != ".png" for p in outputs):
        raise ValueError("Use a PNG path for one size, a directory for multiple sizes")
    results = []
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        if args.command == "capture":
            from unity_capture import execute, wait_editor
            from duo import PROJECTS

            key = str(root)
            PROJECTS[key] = root
            try:
                error = wait_editor(key)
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
                )
            finally:
                PROJECTS.pop(key, None)
        else:
            from offline_ui import Preview

            preview = Preview(root, prefab, args.font)
            if args.data:
                preview.configure(json.loads(args.data.read_text("utf-8-sig")))
        for i, ((w, h), path) in enumerate(zip(sizes, outputs)):
            warnings, nodes = [], []
            if args.command == "render":
                image, warnings, nodes = preview.draw(
                    w, h, args.fill_root, args.reference, args.match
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
            results.append(
                dict(
                    source="offline-estimate" if args.command == "render" else "unity",
                    width=w,
                    height=h,
                    path=str(path),
                    warnings=warnings,
                    nodes=nodes,
                )
            )
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["capture", "render"])
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--host", required=True)
    parser.add_argument("--size", action="append", type=size, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--fill-root", action="store_true")
    parser.add_argument("--font", help="Offline substitute TTF, TTC or OTF file")
    parser.add_argument("--data", type=Path, help="Offline node and list overrides")
    parser.add_argument("--reference", type=size, help="External canvas reference size")
    parser.add_argument(
        "--match", type=float, default=0, help="Width (0) to height (1)"
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        results = run(args)
    except Exception as exc:
        print(
            json.dumps({"error": str(exc)}) if args.json else str(exc), file=sys.stderr
        )
        sys.exit(1)
    if args.json:
        print(json.dumps(results))
    else:
        for result in results:
            print(result["source"], result["path"])
            for warning in result["warnings"]:
                print(warning, file=sys.stderr)
