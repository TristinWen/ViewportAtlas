"""A local, script-free index of evidence with relative, escaped links."""

from html import escape
from urllib.parse import quote
import os
import json
import tempfile
import math


def _publish_if_changed(path, text):
    if path.is_symlink():
        raise ValueError("Unsafe report path")
    try:
        if path.read_text(encoding="utf8") == text:
            return False
    except (FileNotFoundError, UnicodeDecodeError):
        pass
    with tempfile.NamedTemporaryFile("w", encoding="utf8", dir=path.parent, delete=False) as temp:
        temp.write(text)
    os.replace(temp.name, path)
    return True


def save_report(path, data):
    return _publish_if_changed(path, json.dumps(data, ensure_ascii=False, indent=2))


def _viewer(row, groups, base, size):
    """Native CSS resize handle acts as a comparison wipe without scripts."""
    overlay = []
    for g in groups:
        if g["case"] != row["case"] or g.get("worstSize") != size or not g.get("rect"):
            continue
        x,y,w,h = map(float, g["rect"])
        title = escape(g["path"])
        overlay.append(f'<rect x="{x}" y="{y}" width="{max(0,w)}" height="{max(0,h)}"><title>{title}</title></rect>')
    svg = (f'<svg viewBox="0 0 {int(row["width"])} {int(row["height"])}" aria-hidden="true">'
           + "".join(overlay)+"</svg>")
    sources = []
    if row.get("approvedImage"):
        sources.append(("Approved",quote(row["approvedImage"])))
    if "mae" in row:
        folder = base.rsplit("/",1)[0]
        sources.extend([("Unity",folder+"/unity.png"), ("Difference",folder+"/diff.png")])
    if not sources and not overlay:
        return ""
    options = []
    for label,path in sources or [("Offline",None)]:
        compare = (f'<div class="wipe"><img loading="lazy" alt="{label}" src="{path}"></div>'
                   if path else "")
        options.append(
            f'<details><summary>{label} · Offline</summary>'
            '<label><input type="checkbox" class="zoom"> Zoom 2×</label> '
            '<label><input type="checkbox" class="outline" checked> Findings</label> '
            + ('<label><input type="checkbox" class="before"> Before</label> '
               '<label><input type="checkbox" class="after"> After</label> '
               '<small>Drag lower right of overlay</small>' if path else "")
            + f'<div class="pan"><div class="stack"><img loading="lazy" alt="Offline" src="{base}.png">{compare}{svg}</div></div></details>')
    return "".join(options)


def _coordinate_view(root, row, groups, base, size, frame):
    """Trace-only projection of existing geometry. No scripts or extra assets."""
    if not row.get("trace"):
        return ""
    path = root / row["case"] / size / "offline.json"
    if not path.resolve().is_relative_to(root.resolve()) or not path.is_file():
        return ""
    data = json.loads(path.read_bytes())
    nodes = data.get("nodes", [])
    if not nodes:
        return ""
    width, height = int(row["width"]), int(row["height"])
    scale = float(nodes[0].get("canvasScale", 1))
    if min(width, height, scale) <= 0 or not math.isfinite(scale):
        return ""
    flagged = {
        item["path"]
        for item in groups
        if item["case"] == row["case"] and size in item.get("sizes", [])
    }
    candidates = [n for n in nodes if n.get("trace") and n.get("rect")]
    if not candidates:
        return ""
    candidates.sort(
        key=lambda n: (
            n["path"] not in flagged,
            not n.get("interactive"),
            not n.get("graphic"),
        )
    )
    button = f"space-{frame}"
    tag = f'<svg viewBox="0 0 {width} {height}" aria-hidden="true">'
    parts = [
        '<details class="coordinates"><summary>Coordinates &amp; anchors</summary>'
    ]
    modes = (
        ("px", "Screen px · top left, Y ↓"),
        ("units", f"Layout units · bottom left, Y ↑ · {scale:.4g} px/unit"),
        ("fraction", "Normalized · top left, Y ↓ · 0–1"),
    )
    for i, (mode, description) in enumerate(modes):
        checked = "checked" if not i else ""
        parts.append(
            f'<label><input type="radio" name="{button}" class="use-{mode}" {checked}>{description}</label> '
        )
    parts.append('<div class="coord-field"><div class="coord-canvas">')
    if not row.get("geometryOnly"):
        parts.append(f'<img loading="lazy" alt="Offline" src="{base}.png">')
    parts.append(tag)
    for rect,kind in zip(nodes[0].get("occlusions",[]),nodes[0].get("occlusionTypes",[])):
        x,y,w,h=map(float,rect)
        parts.append(f'<rect class="obstruction" x="{x}" y="{y}" width="{w}" height="{h}"/>'
                     f'<text x="{x+3}" y="{y+width*.025}" font-size="{width*.02}">{escape(str(kind))}</text>')
    pixel = max(width, height) * 0.014
    for step in range(1, 4):
        v = step / 4
        x, y = width * v, height * v
        parts.append(f'<path class="ruler" d="M{x},0V{height}M0,{y}H{width}"/>')
        for mode, xlabel, ylabel in (
            ("px", x, y),
            ("units", x / scale, (height - y) / scale),
            ("fraction", v, v),
        ):
            parts.append(
                f'<g class="space-{mode}" font-size="{pixel}">'
                f'<text x="{x + 2}" y="{pixel * 1.3}">{xlabel:.5g}</text>'
                f'<text x="3" y="{y - 2}">{ylabel:.5g}</text></g>'
            )
    parts.append('</svg></div><div class="coord-list">')

    def bbox(values):
        x, y, w, h = map(float, values)
        return f'<rect x="{x}" y="{y}" width="{max(w, 0)}" height="{max(h, 0)}"/>'

    def values(coords):
        return ", ".join(f"{float(x):.5g}" for x in coords)

    # Bound DOM growth for traced, pooled lists. Complete coordinates remain in Nodes.
    for i, node in enumerate(candidates[:32]):
        trace = node["trace"]
        x, bottom, w, h = map(float, trace["logicalRect"])
        left, lower, pw, ph = map(float, trace["parentRect"])
        corners = trace["worldCorners"]
        anchors = trace["anchors"]
        shape = " ".join(f"{float(a)},{float(b)}" for a, b in corners)
        checked = "checked" if not i else ""
        parts.append(
            f'<label><input type="radio" name="node-{frame}" {checked}>'
            + tag
            + f'<g class="space-px">{bbox(node["rect"])}</g>'
            + f'<polygon class="space-fraction" points="{shape}"/>'
            + '<g class="space-units">'
            + bbox((x, height - bottom - h, w, h))
        )
        for anchor in anchors:
            ax = left + pw * float(anchor["x"])
            ay = height - lower - ph * float(anchor["y"])
            parts.append(
                f'<path class="anchor" d="M{ax},0V{height}M0,{ay}H{width}"/>'
                f'<circle cx="{ax}" cy="{ay}" r="{pixel * 0.35}"/>'
            )
        status=node.get("access",{})
        hint=escape(f" · {status['kind']} {status['status']} ({status['ratio']:.1%})") if status else ""
        parts.append(
            "</g></svg>"+hint
            + escape(str(node["path"]))
            + f'<small class="space-px"> · x, y, w, h = {values(node["rect"])}</small>'
            f'<small class="space-units"> · x, y, w, h = {values(n / scale for n in (x, bottom, w, h))}'
            " · anchors "
            + " → ".join(values((a["x"], a["y"])) for a in anchors)
            + "</small>"
            '<small class="space-fraction"> · corners '
            + " · ".join(
                values((float(a) / width, float(b) / height)) for a, b in corners
            )
            + "</small></label>"
        )
    parts.append(
        "</div></div><small>Layout shows the allocation before transforms. Dashed lines mark parent anchors. "
        f"Showing {min(32, len(candidates))} of {len(candidates)} nodes.</small></details>"
    )
    return "".join(parts)


def publish(root, rows, groups):
    page = root / "index.html"
    content = [
        """<!doctype html><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src 'self' file:">
<title>ViewportAtlas · UI review</title>
<style>
body{background:#101622;color:#edf2fa;max-width:1200px;margin:auto;padding:4vw;font:16px/1.5 system-ui}
small,a{color:#77e8ce}h1{letter-spacing:-.04em}h2{margin-top:2em}
article{border-top:1px solid #35435b;padding:1em 0;overflow-wrap:anywhere}
strong{color:#ffc683}section{display:grid;gap:16px;grid-template-columns:repeat(auto-fill,minmax(230px,1fr))}
figure{margin:0;padding:14px;border-radius:12px;background:#1c2739;overflow-wrap:anywhere}
img{display:block;object-fit:contain;width:100%;height:240px;background:#0c111b;margin:8px 0}
article img{height:140px;max-width:320px}summary{cursor:pointer}
.pan{overflow:auto;max-height:75vh;background:#0c111b}.stack{position:relative;container-type:inline-size}
.stack img,.stack svg{width:100%;height:auto;margin:0}.stack svg{position:absolute;inset:0;fill:none;stroke:#ff734f;stroke-width:4;pointer-events:none}
.wipe{position:absolute;inset:0 auto 0 0;overflow:hidden;resize:horizontal;width:50%;max-width:100%;border-right:2px solid #77e8ce}
.wipe img{width:100cqw}details:has(.zoom:checked) .stack{width:200%}
details:not(:has(.outline:checked)) .stack svg{display:none}
.coordinates .coord-field{position:relative}
.coordinates .coord-canvas{position:relative;background:#101622}
.coordinates svg{display:block;width:100%;height:auto;stroke:#ffbf69;stroke-width:2px;fill:none;pointer-events:none}
.coordinates svg *{vector-effect:non-scaling-stroke}
.coordinates .coord-list svg,.coord-canvas img{position:absolute;inset:0;margin:0;height:auto}
.coord-canvas svg{position:relative}
.coord-list{max-height:14em;overflow:auto}
.coord-list label{display:block;padding:.3em}
.coord-list label:has(input:checked){background:#294355}
.coordinates svg text{fill:#fff;stroke:#0a1520;stroke-width:2px;paint-order:stroke}
.coordinates .ruler{stroke:#adbecb;opacity:.62;stroke-width:1px;stroke-dasharray:3 5}
.coordinates .obstruction{stroke:#f18389;fill:#ff66874a;stroke-width:1px}
.coordinates .anchor{stroke:#77e8ce;stroke-width:1.5px;stroke-dasharray:5 3}
.coordinates circle{fill:#77e8ce}
.coordinates .coord-list input:not(:checked)+svg,
.coordinates:not(:has(.use-px:checked)) .space-px,
.coordinates:not(:has(.use-units:checked)) .space-units,
.coordinates:not(:has(.use-fraction:checked)) .space-fraction{display:none}
details:has(.before:checked) .wipe{width:100%!important}details:has(.after:checked) .wipe{display:none}
figure:has(details[open]){grid-column:1/-1}details{margin-top:12px}
</style><small>VIEWPORTATLAS / OFFLINE ESTIMATES</small><h1>UI review</h1>"""
    ]
    flagged = sum(bool(r.get("quality", {}).get("needsReview")) for r in rows)
    content.append(
        f"{len(rows)} frames · {len(groups)} finding groups · {flagged} frames requiring review"
    )
    content.append(
        '<p><a href="issues.json">All findings</a> · <a href="suite.json">Frame data</a> · <a href="coverage.json">Coverage</a> · <a href="exemptions.json">Exemptions</a></p>'
    )
    for item in groups:
        title = escape(f"{item['priority']} · {item['kind']}")
        label = escape(f"{item['case']} / {item['path']} · {item['fileID']}")
        content.append(
            f"<article><strong>{title}</strong> &nbsp; {label}<br>"
            + escape(", ".join(item["sizes"]))
        )
        if "groupId" in item:
            info = (f"{item['groupId']} · {item['riskReason']} · first {item['firstSize']} · "
                    f"worst {item['worstSize']} · ancestor {item['firstAffectedAncestor']} · "
                    f"{item['affectedDescendants']} affected descendants")
            content.append("<br><small>"+escape(info)+"</small>")
        if item.get("evidenceType") == "diagram":
            content.append("<br>Diagram only · "+escape(str(item.get("edgeDistance")))+" px outside")
        if "example" in item:
            src = quote(item["example"])
            content.append(
                f'<a href="{src}"><img loading="lazy" alt="Evidence" src="{src}"></a>'
            )
        content.append("</article>")
    content.append("<h2>All previews</h2><section>")
    for frame,row in enumerate(rows):
        size = f"{row['width']}x{row['height']}"
        base = quote(row["case"], safe="") + "/" + size + "/offline"
        label = escape(row["case"])
        warnings = row.get("quality", {}).get("warnings", {})
        detail = escape(" · ".join(f"{k} {v}" for k, v in warnings.items()))
        if row.get("geometryOnly"):
            preview = "<p>Geometry only · pixels pending · no crops</p>"
        else:
            preview = f'<a href="{base}.png"><img loading="lazy" alt="{label}" src="{base}.png"></a>'
            preview += _viewer(row, groups, base, size)
        preview += _coordinate_view(root,row,groups,base,size,frame)
        content.append(f'<figure>{label} · {size}{preview}<a href="{base}.json">Nodes</a> {detail}</figure>')
    content.append("</section>")
    _publish_if_changed(page, "\n".join(content))
    return str(page)
