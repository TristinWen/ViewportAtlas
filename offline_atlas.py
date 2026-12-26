"""Read static multi-page TMP Alpha8 distance fields from text assets."""

import re
from dataclasses import dataclass, field
from functools import lru_cache

import yaml
from PIL import Image

from offline_assets import HEADER, LOADER


@lru_cache(maxsize=256)
def alpha_curve(opacity, gain, expand):
    return [
        round(opacity * min(1, max(0, (v / 255 - 0.5) * gain + 0.5 + expand)))
        for v in range(256)
    ]


@dataclass
class Atlas:
    image: Image.Image
    glyphs: dict
    point: float
    padding: int
    baseline: float
    pages: tuple = ()
    pairs: dict = field(default_factory=dict)

    def kerning(self, left, right, px):
        if not self.pairs or len(left) != 1 or len(right) != 1:
            return 0
        key = (self.glyphs[ord(left)]["m_Index"], self.glyphs[ord(right)]["m_Index"])
        return self.pairs.get(key, 0) * px / self.point

    def advance(self, c, px):
        glyph = self.glyphs.get(ord(c)) if len(c) == 1 else None
        if glyph is None:
            return None
        return glyph["m_Metrics"]["m_HorizontalAdvance"] * px / self.point

    def paint(
        self, image, c, x, baseline, px, fill, *, stroke=0, outline=None, shadow=None
    ):
        glyph = self.glyphs.get(ord(c)) if len(c) == 1 else None
        if glyph is None:
            return False
        page = self.pages[glyph.get("m_AtlasIndex", 0)] if self.pages else self.image
        rect = glyph["m_GlyphRect"]
        w, h = rect["m_Width"], rect["m_Height"]
        if not w or not h:
            return True
        u, v = rect["m_X"], rect["m_Y"]
        metrics = glyph["m_Metrics"]
        factor = px / self.point
        pad = min(self.padding, u, v, page.width - u - w, page.height - v - h)
        if pad < 0:
            return False
        size = tuple(max(1, round((n + 2 * pad) * factor)) for n in (w, h))
        if size[0] * size[1] > 4000000:
            return False
        roi = page.crop(
            (
                u - pad,
                page.height - v - h - pad,
                u + w + pad,
                page.height - v + pad,
            )
        )
        sdf = roi.resize(size, Image.Resampling.BILINEAR)
        gain = max(0.01, (self.padding + 1) * factor)
        left = round(x + (metrics["m_HorizontalBearingX"] - pad) * factor)
        top = round(baseline - (metrics["m_HorizontalBearingY"] + pad) * factor)

        def draw(color, width, dx=0, dy=0):
            tile = Image.new("RGBA", size, color)
            tile.putalpha(sdf.point(alpha_curve(color[3], gain, width)))
            image.alpha_composite(tile, (left + round(dx), top + round(dy)))

        if shadow:
            color, width, sx, sy = shadow
            draw(color, width * px, sx * px, sy * px)
        if outline:
            color, width = outline
            draw(color, stroke + width * px)
        draw(fill, stroke)
        return True


def read_page(text):
    # _typelessdata is raw hexadecimal. SafeLoader converts digit-only pages
    # to integers and drops leading zeros unless the scalar is isolated.
    raw = re.search(r"(?m)^ +_typelessdata: *['\"]?([0-9a-fA-F]+)['\"]?[ \t\r]*$", text)
    if not raw:
        raise ValueError("missing inline texture bytes")
    tex = yaml.load(text[: raw.start()] + text[raw.end() :], Loader=LOADER).get(
        "Texture2D", {}
    )
    if tex.get("m_TextureFormat") != 1:
        raise ValueError("only Alpha8 is supported")
    width, height = tex["m_Width"], tex["m_Height"]
    if (
        min(width, height) < 1
        or width * height > 4194304
        or raw.end(1) - raw.start(1) < 2 * width * height
    ):
        raise ValueError("invalid or oversized Alpha8 page")
    pixels = bytes.fromhex(text[raw.start(1) : raw.start(1) + 2 * width * height])
    return Image.frombytes("L", (width, height), pixels).transpose(
        Image.Transpose.FLIP_TOP_BOTTOM
    )


def load_atlas(path, warnings=None):
    warnings = [] if warnings is None else warnings
    if path.stat().st_size > 48000000:
        warnings.append(f"{path.name}: TMP atlas over 48 MB, using font fallback")
        return None
    parts = HEADER.split(path.read_text("utf-8-sig"))
    blocks = {parts[i]: parts[i + 2] for i in range(1, len(parts), 3)}
    for text in blocks.values():
        if "m_GlyphTable:" not in text:
            continue
        data = yaml.load(text, Loader=LOADER).get("MonoBehaviour", {})
        if data.get("m_AtlasPopulationMode") != 0 or not data.get("m_CharacterTable"):
            return None
        textures = data.get("m_AtlasTextures") or []
        if not 1 <= len(textures) <= 16:
            warnings.append(
                f"{path.name}: unsupported TMP page count, using font fallback"
            )
            return None
        pages = []
        for n, ref in enumerate(textures):
            try:
                page = read_page(blocks[str(ref["fileID"])])
            except (KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
                reason = (
                    "missing local texture"
                    if isinstance(exc, KeyError)
                    else "bad metadata"
                    if isinstance(exc, (TypeError, yaml.YAMLError))
                    else str(exc)[:80]
                )
                warnings.append(
                    f"{path.name}: TMP page {n} ({reason}), using font fallback"
                )
                page = None
            pages.append(page)
        if not any(pages):
            return None
        glyphs = {}
        invalid = False
        for g in data["m_GlyphTable"]:
            slot = g.get("m_AtlasIndex", 0)
            if not 0 <= slot < len(pages):
                invalid = True
            elif pages[slot] is not None:
                page = pages[slot]
                rect = g.get("m_GlyphRect", {})
                x, y, w, h = (
                    rect.get(k, -1) for k in ("m_X", "m_Y", "m_Width", "m_Height")
                )
                metrics = g.get("m_Metrics", {})
                if (
                    min(x, y, w, h) < 0
                    or x + w > page.width
                    or y + h > page.height
                    or "m_HorizontalAdvance" not in metrics
                ):
                    invalid = True
                    continue
                glyphs[g["m_Index"]] = g
        if invalid:
            warnings.append(
                f"{path.name}: invalid TMP atlas index or glyph bounds, using font fallback"
            )
        chars = {
            c["m_Unicode"]: glyphs[c["m_GlyphIndex"]]
            for c in data["m_CharacterTable"]
            if c["m_GlyphIndex"] in glyphs
        }
        face = data["m_FaceInfo"]
        point = face["m_PointSize"]
        if point <= 0:
            raise ValueError("invalid TMP point size")
        pairs = {}
        table = data.get("m_FontFeatureTable") or {}
        for row in table.get("m_GlyphPairAdjustmentRecords") or []:
            a = row.get("m_FirstAdjustmentRecord", {})
            b = row.get("m_SecondAdjustmentRecord", {})
            if "m_GlyphIndex" in a and "m_GlyphIndex" in b:
                pairs[a["m_GlyphIndex"], b["m_GlyphIndex"]] = sum(
                    r.get("m_GlyphValueRecord", {}).get("m_XAdvance", 0) for r in (a, b)
                )
        return Atlas(
            next(page for page in pages if page),
            chars,
            point,
            data["m_AtlasPadding"],
            (face["m_AscentLine"] + face["m_DescentLine"]) / (2 * point),
            tuple(pages),
            pairs,
        )
    return None
