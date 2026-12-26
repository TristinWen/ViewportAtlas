"""Minimal, data-only layout reproductions. Never export source assets or raw text."""

from base64 import b64encode, b64decode
import os
import tempfile
from io import BytesIO
from pathlib import Path
import json
import math
import re

from PIL import Image, ImageDraw

import atlas_relations as relations
from atlas_checks import detect
from atlas_quality import diagnostics


NUMERIC_FIELDS = (
    "rect",
    "visibleRect",
    "inkRect",
    "clip",
    "sourceSize",
    "scrollAxes",
    "canvasScale",
    "safeRect",
    "occlusions",
    "drawOrder",
    "hidden",
    "masked",
    "interactive",
    "alpha",
    "drawn",
    "alphaCoverage",
    "alphaGrid",
    "alphaRect",
    "raycast",
    "fontSize",
    "requestedFontSize",
    "ignoreLayout",
    "passiveLeaf",
    "rawImage",
)
CHECK_FIELDS = (
    "tolerance",
    "stretchRatio",
    "driftTolerance",
    "includeMasked",
    "strictBounds",
    "minTouch",
    "minSpacing",
    "minFont",
    "minFontRatio",
    "minWidthScale",
    "occlusionRatio",
    "checkParent",
    "checkEvents",
    "checkOcclusion",
)
DRIFT = {"edge-drift", "spacing-drift", "alignment-drift"}


def _read(path):
    if path.is_symlink():
        raise ValueError("Unsafe input")
    return json.loads(path.read_bytes())


def _numeric(v):
    if isinstance(v, (list, tuple)):
        return [_numeric(i) for i in v]
    if v is not None and (type(v) not in (bool, int, float) or not math.isfinite(v)):
        raise ValueError("Unexpected non-numeric value")
    return v


def _options(raw):
    data = {k: _numeric(raw[k]) for k in CHECK_FIELDS if k in raw}
    if "referenceSize" in raw and re.fullmatch(
        "[0-9]+x[0-9]+", str(raw["referenceSize"])
    ):
        data["referenceSize"] = raw["referenceSize"]
    return data


def _alias(path, names):
    if not path:
        return "n0"
    ids = []
    parent = ""
    for part in path.split("/"):
        parent += "/" + part
        ids.append(names.setdefault(parent, "n" + str(len(names) + 1)))
    return "/".join(ids)


def _node(n, names, redaction):
    result = {k: _numeric(n[k]) for k in NUMERIC_FIELDS if k in n}
    result["path"] = _alias(n["path"], names)
    result["fileID"] = result["path"].split("/")[-1]
    if n.get("graphic") in ("text", "image"):
        result["graphic"] = n["graphic"]
    if n.get("tmp"):
        tmp = n["tmp"]
        result["tmp"] = {
            k: _numeric(tmp[k])
            for k in (
                "fontSize",
                "requestedFontSize",
                "fontPixels",
                "widthScale",
                "missingGlyphs",
                "truncated",
                "lines",
                "excess",
                "overflowFlag",
                "widthRisk",
            )
            if k in tmp and isinstance(tmp[k], (bool, int, float, list))
        }
    if (
        n.get("missingGlyphs")
        or n.get("firstMissing")
        or (n.get("tmp") or {}).get("firstMissing")
    ):
        result["missingGlyphs"] = [1]
    if redaction == "lengths":
        for k in ("textLength", "textLines"):
            if k in n:
                result[k] = _numeric(n[k])
    return result


def _preview(frame):
    width, height = frame["width"], frame["height"]
    scale = min(384 / width, 384 / height)
    image = Image.new(
        "RGB", (max(1, round(width * scale)), max(1, round(height * scale))), "#142332"
    )
    draw = ImageDraw.Draw(image)
    for n in frame["nodes"]:
        x, y, w, h = n["rect"]
        x, y = x * scale, y * scale
        r, b = x + max(w * scale, 1), y + max(h * scale, 1)
        draw.rectangle(
            (x, y, r, b), outline="#88ccbc" if not n.get("graphic") else "#ffa55b"
        )
        if n.get("graphic") == "text":
            draw.line((x, (y + b) / 2, r, (y + b) / 2), fill="#dce8ed", width=2)
    data = BytesIO()
    image.save(data, "PNG")
    return b64encode(data.getvalue()).decode("ascii")


def replay(data):
    if data.get("schema") != "viewportatlas.layout/1":
        raise ValueError("Unsupported layout fixture")
    frames = data["frames"]
    if not 1 <= len(frames) <= 128 or any(len(f["nodes"]) > 256 for f in frames):
        raise ValueError("Fixture outside replay budget")
    options, target = data["options"], data["target"]
    if target["kind"] in DRIFT:
        profiles = {
            f["size"]: relations.profile(f["nodes"], f["width"], f["height"], options)
            for f in frames
        }
        items = relations.compare(profiles, options).get(target["size"], [])
    else:
        frame = next(f for f in frames if f["size"] == target["size"])
        items = detect(frame, frame["width"], frame["height"], options)
    return dict(
        reproduced=any(
            all(item.get(k) == value for k, value in target.items() if k != "size")
            for item in items
        ),
        rule=target["kind"],
        samples=len(frames),
        nodes=sum(len(f["nodes"]) for f in frames),
    )


def load(path):
    if not path or Path(path).stat().st_size > 8 * 1024 * 1024:
        raise ValueError("Specify a local fixture of at most 8 MiB")
    return replay(_read(Path(path)))


def export(root, group, redaction, destination=None):
    if redaction not in ("geometry", "lengths"):
        raise ValueError("Invalid redaction")
    finding = next(
        (g for g in _read(root / "groups.json") if g["groupId"] == group), None
    )
    if not finding:
        raise ValueError("Unknown issue group")
    names = {}
    case, size, kind = finding["case"], finding["worstSize"], finding["kind"]
    if not re.fullmatch("[a-z][a-z0-9-]{0,63}", kind):
        raise ValueError("Unexpected rule")
    target = dict(size=size, kind=kind, path=_alias(finding["path"], names))
    wanted = [finding["path"]]
    if finding.get("other"):
        wanted.append(finding["other"])
        target["other"] = _alias(finding["other"], names)
    directory = root / case
    if directory.resolve() != directory or not directory.is_relative_to(root):
        raise ValueError("Unsafe case folder")
    if not re.fullmatch("[0-9]+x[0-9]+", size):
        raise ValueError("Invalid frame size")
    cache = _read(directory / size / "checks.json")
    options = _options(cache.get("replayOptions", {}))
    if kind == "assertion":
        rule = next(
            (
                r
                for r in cache.get("assertions", [])
                if r.get("id") == finding.get("assertion")
            ),
            None,
        )
        if rule is None:
            raise ValueError("Please regenerate assertions before exporting")
        rule = {
            k: v
            for k, v in rule.items()
            if k in ("kind", "edge", "axis", "value", "tolerance")
        }
        rule["path"] = target["path"]
        if "other" in target:
            rule["other"] = target["other"]
        options["assertions"] = [rule]
    frames = []
    for row in _read(root / "suite.json"):
        if row["case"] != case:
            continue
        w, h = int(row["width"]), int(row["height"])
        current = f"{w}x{h}"
        if current != size and kind not in DRIFT:
            continue
        folder = directory / current
        if folder.resolve() != folder:
            raise ValueError("Unsafe sample")
        if current != size and _read(folder / "checks.json").get("layout") != cache.get(
            "layout"
        ):
            continue
        raw = _read(folder / "offline.json")
        selected = [
            n
            for n in raw["nodes"]
            if any(n["path"] == p or p.startswith(n["path"] + "/") for p in wanted)
        ]
        nodes = [_node(n, names, redaction) for n in selected]
        codes = raw.get("diagnostics") or diagnostics(raw["nodes"], raw["warnings"])
        warnings = [
            dict(path=_alias(d["path"], names), code=d["code"])
            for d in codes
            if d.get("path") in wanted
            and d.get("code")
            in ("text-overflow", "texture-unresolved", "missing-glyph")
        ]
        frames.append(
            dict(size=current, width=w, height=h, nodes=nodes, warnings=warnings)
        )
    data = dict(
        schema="viewportatlas.layout/1",
        redaction=redaction,
        target=target,
        options=options,
        frames=frames,
    )
    summary = replay(data)
    if not summary["reproduced"]:
        raise ValueError(
            "Redacted fixture did not reproduce the targeted rule. No file written."
        )
    data["previewPng"] = _preview(next(f for f in frames if f["size"] == size))
    content = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if len(content.encode()) > 8 * 1024 * 1024:
        raise ValueError("Fixture outside replay budget")
    preview = root / "fixture-preview.png"
    if preview.is_symlink():
        raise ValueError("Unsafe preview path")
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as file:
        file.write(b64decode(data["previewPng"]))
    os.replace(file.name, preview)
    if destination:
        with Path(destination).open("x", encoding="utf8") as file:
            file.write(content)
    return dict(
        **summary,
        preview=str(preview),
        redaction=redaction,
        bytes=len(content.encode()),
        rawText=False,
        assets=False,
        placeholder=True,
        path=str(destination) if destination else None,
    )
