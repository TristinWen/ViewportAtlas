"""A local, script-free index of evidence with relative, escaped links."""

from html import escape
from urllib.parse import quote
import os
import json
import tempfile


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
details:not(:has(.outline:checked)) svg{display:none}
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
    for row in rows:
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
        content.append(f'<figure>{label} · {size}{preview}<a href="{base}.json">Nodes</a> {detail}</figure>')
    content.append("</section>")
    _publish_if_changed(page, "\n".join(content))
    return str(page)
