"""A local, script-free index of evidence with relative, escaped links."""

from html import escape
from urllib.parse import quote
import os
import tempfile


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
</style><small>VIEWPORTATLAS / OFFLINE ESTIMATES</small><h1>UI review</h1>"""
    ]
    flagged = sum(bool(r.get("quality", {}).get("needsReview")) for r in rows)
    content.append(
        f"{len(rows)} frames · {len(groups)} finding groups · {flagged} frames with render warnings"
    )
    content.append(
        '<p><a href="issues.json">All findings</a> · <a href="suite.json">Frame data</a></p>'
    )
    for item in groups:
        title = escape(f"{item['priority']} · {item['kind']}")
        label = escape(f"{item['case']} / {item['path']} · {item['fileID']}")
        content.append(
            f"<article><strong>{title}</strong> &nbsp; {label}<br>"
            + escape(", ".join(item["sizes"]))
        )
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
        content.append(
            f'<figure>{label} · {size}<a href="{base}.png"><img loading="lazy" alt="{label}" src="{base}.png"></a><a href="{base}.json">Nodes</a> {detail}</figure>'
        )
    content.append("</section>")
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf8", dir=root, delete=False
    ) as temp:
        temp.write("\n".join(content))
    os.replace(temp.name, page)
    return str(page)
