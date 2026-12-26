"""Compare editor and offline previews at every size in a configured profile."""

import argparse
import json
import base64
from pathlib import Path
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageStat
from offline_ui import Preview

CLEAR = (33, 46, 61)


def structural_similarity(left, right, box):
    """Mean luminance SSIM on non-overlapping 8x8 windows including edge blocks."""
    import numpy as np

    x, y, right_edge, bottom = box
    total = count = 0
    for top in range(y, bottom, 256):
        area = (x, top, right_edge, min(top + 256, bottom))

        def blocks(image):
            a = np.asarray(image.crop(area).convert("L"), dtype=np.float64)
            a = np.pad(a, [(0, -n % 8) for n in a.shape], mode="edge")
            return a.reshape(a.shape[0] // 8, 8, -1, 8)

        a, b = blocks(left), blocks(right)

        def avg(z):
            return z.mean(axis=(1, 3))

        u, v = avg(a), avg(b)
        c1, c2 = 2.55**2, 7.65**2
        scores = (
            (2 * u * v + c1)
            * (2 * (avg(a * b) - u * v) + c2)
            / ((u * u + v * v + c1) * (avg(a * a + b * b) - u * u - v * v + c2))
        )
        total += scores.sum()
        count += scores.size
    return round(float(total / count), 5)


def delta_stats(native, offline):
    if native.size != offline.size:
        raise ValueError("Frame sizes differ")
    bg = Image.new("RGB", native.size, CLEAR)
    box = ImageChops.difference(native, bg).getbbox()
    if not box or not native.getbbox():
        raise ValueError("Empty comparison")
    del bg
    diff = ImageChops.difference(native, offline)
    # A changed pixel outside the native bounds is necessarily offline content.
    full = (0, 0, *native.size)
    if box != full:
        changed = diff.getbbox()
        if changed:
            box = (
                min(box[0], changed[0]),
                min(box[1], changed[1]),
                max(box[2], changed[2]),
                max(box[3], changed[3]),
            )
    region = diff if box == full else diff.crop(box)
    r, g, b = region.split()
    hist = ImageChops.lighter(ImageChops.lighter(r, g), b).histogram()
    return diff, dict(
        bounds=box,
        ssim8=structural_similarity(native, offline, box),
        mae=round(sum(ImageStat.Stat(region).mean) / 3, 3),
        within10=round(100 * sum(hist[:11]) / sum(hist), 2),
    )


def layout_stats(sample, nodes, h):
    from collections import Counter

    paths = [node["path"].partition("/")[2] for node in nodes]
    counts = Counter(paths)
    bypath = {path: node for path, node in zip(paths, nodes) if counts[path] == 1}
    meshes = {entry[0] for entry in sample.get("tmp", []) if len(entry) == 1}
    owners = {}
    unmatched = []
    names = [
        base64.b64decode(box[0]).decode()
        if sample.get("encoding") == "base64"
        else box[0]
        for box in sample["boxes"]
    ]
    sources = sample.get("sourceIds", [])
    if sources and len(sources) != len(names):
        raise ValueError("Native identity count differs")
    if sources:

        def label(name, source):
            return (
                name + "@" + str(source).rsplit("/", 1)[-1]
                if source and (counts[name] > 1 or native[name] > 1)
                else name
            )

        native = Counter(names)
        paths = [label(path, node.get("sourceId")) for path, node in zip(paths, nodes)]
        names = [label(name, source) for name, source in zip(names, sources)]
        counts = Counter(paths)
        bypath = {k: n for k, n in zip(paths, nodes) if counts[k] == 1}
    native = Counter(names)
    errors = {}
    for index, (name, l, b, r, t, *_) in enumerate(sample["boxes"]):
        path = names[index]
        target = path
        if index in meshes and path not in bypath:
            parent = path.rpartition("/")[0]
            if (
                native[parent] == 1
                and bypath.get(parent, {}).get("graphic") == "text"
                and native[path] == 1
            ):
                target = parent
                owners[path] = parent
        if target not in bypath or native[path] != 1:
            unmatched.append(path)
            continue
        if target in bypath:
            x, y, w, height = bypath[target]["rect"]
            errors[path] = round(
                max(
                    abs(l - x), abs(h - t - y), abs(r - x - w), abs(h - b - y - height)
                ),
                3,
            )
    text = dict(total=0, compared=0, sameLines=0, tp=0, tn=0, fp=0, fn=0, truncated=0)
    mismatches = []
    line_details = []
    for index, *info in sample.get("tmp", []):
        if not info:
            continue
        lines, overflow, truncated, *details = info
        text["total"] += 1
        text["truncated"] += int(truncated)
        path = names[index]
        tmp = bypath.get(path, {}).get("tmp")
        if native[path] != 1 or not tmp or "overflowFlag" not in tmp:
            mismatches.append(dict(path=path, missing=True))
            continue
        text["compared"] += 1
        text["sameLines"] += int(lines == tmp["lines"])
        if len(details) >= 2:
            observed_size, native_lines = details[:2]
            actual_lines = tmp.get("lineMetrics", [])
            paired = list(zip(native_lines, actual_lines))
            line_details.append(
                dict(
                    path=path,
                    unityFontSize=observed_size,
                    offlineFontSize=tmp.get("fontSize"),
                    nativeCharacterRanges=[line[:2] for line in native_lines],
                    offlineCharacterRanges=[
                        [line.get("firstCharacter"), line.get("lastCharacter")]
                        for line in actual_lines
                    ],
                    offlineClusterRanges=[
                        [line.get("firstCluster"), line.get("lastCluster")]
                        for line in actual_lines
                    ],
                    baselineErrors=[
                        round(abs(pair[2] - line["baseline"]), 3)
                        for pair, line in paired
                    ],
                    complete=len(paired) == lines == tmp["lines"],
                )
            )
        predicted = tmp["overflowFlag"]
        text[("t" if predicted == overflow else "f") + ("p" if predicted else "n")] += 1
        observed = tmp.get("truncated", tmp.get("truncationFlag"))
        if observed is not None:
            text["truncationCompared"] = text.get("truncationCompared", 0) + 1
            text["truncationAgreed"] = text.get("truncationAgreed", 0) + int(
                bool(observed) == truncated
            )
        if (
            predicted != overflow
            or lines != tmp["lines"]
            or (observed is not None and bool(observed) != truncated)
        ):
            mismatches.append(dict(path=path, unity=info, offline=tmp))
    return dict(
        tmp=text,
        tmpDifferences=mismatches,
        lineDetails=line_details,
        matched=len(errors),
        directMatched=len(errors) - len(owners),
        submeshOwners=owners,
        offlineTotal=len(nodes),
        offlineOnly=sorted(set(bypath) - set(native) - {""}),
        nativeOnly=sorted(set(names) - set(bypath) - set(owners)),
        ambiguous=sorted(
            {k for k in (*native, *counts) if native[k] > 1 or counts[k] > 1}
        ),
        excludedRoots=counts[""],
        unmatched=unmatched,
        total=len(sample["boxes"]),
        maxEdge=max(errors.values(), default=None),
        edgeErrors=errors,
    )


def panel(frames, label, crop=None):
    tw, th = 410, 332
    image = Image.new("RGB", (tw * 3, th + 44), "#101623")
    draw = ImageDraw.Draw(image)
    for i, (im, caption) in enumerate(
        zip(frames, ["Unity", "Offline", "Difference x4"])
    ):
        tile = im.crop(crop) if crop else im.copy()
        tile.thumbnail((tw - 12, th - 8), Image.Resampling.LANCZOS)
        image.paste(
            tile, (tw * i + (tw - tile.width) // 2, 42 + (th - tile.height) // 2)
        )
        draw.text(
            (tw * i + 12, 10),
            caption + "   " + label,
            fill="#d7e6f4",
            font=ImageFont.load_default(size=16),
        )
    return image


def compare(root, host, data, out, fill=False, font=None, profile=None):
    import settings
    from comparison_capture import capture

    settings.configure(profile)
    sizes = list(settings.SIZES.values())
    preview = Preview(root, root / host, font)
    preview.configure(data)
    capture(root, host, data, out / "unity", fill)
    results = sheets(preview, out, sizes, settings.ACTIVE["ref"], fill)
    from output_retention import retain

    retain(
        out,
        "comparison",
        [out / "screens.png", out / "details.png"]
        + [
            p
            for i in range(len(sizes))
            for p in (out / f"offline-{i}.png", out / "unity" / f"{i}.png")
        ],
    )
    return results


def sheets(preview, out, sizes, reference, fill=False):
    results = []
    boards = [Image.new("RGB", (1230, 376 * len(sizes))) for _ in range(2)]
    for i, (w, h) in enumerate(sizes):
        ref = reference[::-1] if w >= h else reference
        match = int(h / ref[1] < w / ref[0])
        layer, warnings, nodes = preview.draw(w, h, fill, ref, match, background=CLEAR)
        offline = layer.convert("RGB")
        offline.save(out / f"offline-{i}.png")
        with Image.open(out / f"unity/{i}.png") as src:
            native = src.convert("RGB")
        sample = json.loads((out / f"unity/{i}.json").read_text(encoding="utf-8-sig"))
        diff, stats = delta_stats(native, offline)
        stats.update(layout_stats(sample, nodes, h))
        stats.update(size=[w, h], warnings=warnings)
        results.append(stats)
        frames = (native, offline, diff.point(lambda n: min(255, 4 * n)))
        for board, crop in zip(boards, [None, stats["bounds"]]):
            board.paste(panel(frames, f"{w} x {h}", crop), (0, i * 376))
    for board, name in zip(boards, ["screens", "details"]):
        board.save(out / f"{name}.png")
    (out / "metrics.json").write_text(json.dumps(results, indent=2), encoding="utf8")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--host", required=True)
    parser.add_argument("--data", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--profile")
    parser.add_argument("--font")
    parser.add_argument("--fill-root", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    target = (root / args.host).resolve()
    if (
        not any(target.is_relative_to(root / d) for d in ("Assets", "Packages"))
        or target.suffix != ".prefab"
    ):
        parser.error("Expected a prefab under Assets or Packages")
    data = json.loads(args.data.read_text(encoding="utf-8-sig")) if args.data else {}
    compare(
        root,
        target.relative_to(root).as_posix(),
        data,
        args.output,
        args.fill_root,
        args.font,
        args.profile,
    )
