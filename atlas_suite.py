"""Render a shared manifest through offline previews, editor batches, or both."""

import argparse, json, shutil, tempfile, time
from pathlib import Path
from PIL import Image
from viewportatlas import size
from offline_ui import Preview, AssetIndex
from compare_ui import CLEAR, delta_stats, layout_stats


def read(path):
    return json.loads(path.read_text("utf-8-sig"))


def execute(root, manifest, output, backend="both", chunk=12, force=False):
    start = time.monotonic()
    if not 1 <= chunk <= 128:
        raise ValueError("batch size must be 1..128")
    root = root.resolve()
    output = output.resolve()
    if any(output.is_relative_to(root / d) for d in ("Assets", "Packages")):
        raise ValueError("Use an output folder outside project assets")
    config = read(manifest)
    reference = size(config.get("reference", "1125x2436"))
    sizes = list(dict.fromkeys(map(size, config["sizes"])))
    if not sizes or not config["cases"]:
        raise ValueError("Empty suite")
    native = []
    rows = []
    index = AssetIndex(root)
    index.start_index()
    used = set()
    for case in config["cases"]:
        name = case["id"]
        if (
            not name.replace("-", "").replace("_", "").isalnum()
            or name.casefold() in used
        ):
            raise ValueError("Invalid or duplicate case id")
        used.add(name.casefold())
        host = case["host"]
        prefab = (root / host).resolve()
        if (
            not any(prefab.is_relative_to(root / d) for d in ("Assets", "Packages"))
            or prefab.suffix != ".prefab"
        ):
            raise ValueError("Invalid prefab")
        data = case.get("data", {})
        if isinstance(data, str):
            data = read(manifest.parent / data)
        fill = case.get("fillRoot", True)
        preview = Preview(root, prefab, index=index)
        preview.configure(data)
        for w, h in sizes:
            folder = output / name / f"{w}x{h}"
            if not folder.resolve().is_relative_to(output):
                raise ValueError("Invalid output")
            folder.mkdir(parents=True, exist_ok=True)
            row = dict(case=name, width=w, height=h, folder=str(folder))
            rows.append(row)
            if backend != "unity":
                ref = reference[::-1] if w >= h else reference
                im, warnings, nodes = preview.draw(
                    w, h, fill, ref, int(h / ref[1] < w / ref[0]), background=CLEAR
                )
                im.save(folder / "offline.png")
                (folder / "offline.json").write_text(
                    json.dumps(dict(warnings=warnings, nodes=nodes)), encoding="utf8"
                )
            if backend != "offline":
                native.append(((host, data, w, h, reference, fill), folder))
    index.flush_index()
    batches = 0
    for offset in range(0, len(native), chunk):
        from native_batch import capture_batch

        group = native[offset : offset + chunk]
        with tempfile.TemporaryDirectory() as tmp:
            pairs = capture_batch(root, [item[0] for item in group], Path(tmp))
            batches += 1
            for (frame, folder), (png, boxes) in zip(group, pairs, strict=True):
                with Image.open(png) as im:
                    if im.size != tuple(frame[2:4]) or all(
                        a == b for a, b in im.convert("RGB").getextrema()
                    ):
                        raise ValueError(f"Invalid native frame {folder}")
                read(boxes)
                shutil.copyfile(png, folder / "unity.png")
                shutil.copyfile(boxes, folder / "unity.json")
    if backend == "both":
        for row in rows:
            folder = Path(row["folder"])
            with (
                Image.open(folder / "offline.png") as off,
                Image.open(folder / "unity.png") as live,
            ):
                diff, metrics = delta_stats(live.convert("RGB"), off.convert("RGB"))
                diff.point(lambda v: min(255, v * 4)).save(folder / "diff.png")
            metrics.update(
                layout_stats(
                    read(folder / "unity.json"),
                    read(folder / "offline.json")["nodes"],
                    row["height"],
                )
            )
            (folder / "metrics.json").write_text(json.dumps(metrics), encoding="utf8")
            row.update({k: metrics[k] for k in ("mae", "matched", "total", "maxEdge")})
    report = output / "suite.json"
    report.write_text(json.dumps(rows, indent=2), encoding="utf8")
    return dict(
        frames=len(rows),
        editorBatches=batches,
        seconds=round(time.monotonic() - start, 2),
        report=str(report),
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--backend", choices=["offline", "unity", "both"], default="both")
    p.add_argument("--chunk", type=int, default=12)
    args = p.parse_args()
    try:
        print(json.dumps(execute(**vars(args))))
    except Exception as e:
        p.exit(1, json.dumps(dict(error=str(e)[:900])) + "\n")
