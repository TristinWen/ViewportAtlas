"""Read static single-page TMP Alpha8 distance fields from text assets."""

from dataclasses import dataclass
from PIL import Image
import yaml
from offline_assets import HEADER, LOADER


@dataclass
class Atlas:
    image: Image.Image
    glyphs: dict
    point: float
    padding: int
    baseline: float

    def advance(self, c, px):
        glyph = self.glyphs.get(ord(c))
        if glyph is None:
            return None
        return glyph["m_Metrics"]["m_HorizontalAdvance"] * px / self.point

    def paint(self, image, c, x, baseline, px, fill):
        glyph = self.glyphs.get(ord(c))
        if glyph is None:
            return False
        rect = glyph["m_GlyphRect"]
        w, h = rect["m_Width"], rect["m_Height"]
        if not w or not h:
            return True
        u, v = rect["m_X"], rect["m_Y"]
        metrics = glyph["m_Metrics"]
        factor = px / self.point
        pad = min(
            self.padding, u, v, self.image.width - u - w, self.image.height - v - h
        )
        if pad < 0:
            return False
        size = tuple(max(1, round((n + 2 * pad) * factor)) for n in (w, h))
        if size[0] * size[1] > 4000000:
            return False
        roi = self.image.crop(
            (
                u - pad,
                self.image.height - v - h - pad,
                u + w + pad,
                self.image.height - v + pad,
            )
        )
        sdf = roi.resize(size, Image.Resampling.BILINEAR)
        gain = max(0.01, (self.padding + 1) * factor)
        alpha = sdf.point(
            [
                round(fill[3] * min(1, max(0, (v / 255 - 0.5) * gain + 0.5)))
                for v in range(256)
            ]
        )
        tile = Image.new("RGBA", size, fill)
        tile.putalpha(alpha)
        left = round(x + (metrics["m_HorizontalBearingX"] - pad) * factor)
        top = round(baseline - (metrics["m_HorizontalBearingY"] + pad) * factor)
        image.alpha_composite(tile, (left, top))
        return True


def load_atlas(path):
    if path.stat().st_size > 24000000:
        return None
    parts = HEADER.split(path.read_text("utf-8-sig"))
    for i in range(1, len(parts), 3):
        text = parts[i + 2]
        if "m_GlyphTable:" not in text:
            continue
        data = yaml.load(text, Loader=LOADER).get("MonoBehaviour", {})
        if data.get("m_AtlasPopulationMode") != 0 or not data.get("m_CharacterTable"):
            return None
        textures = data.get("m_AtlasTextures", [])
        if len(textures) != 1:
            return None
        page = str(textures[0]["fileID"])
        for j in range(1, len(parts), 3):
            if parts[j] != page:
                continue
            tex = yaml.load(parts[j + 2], Loader=LOADER).get("Texture2D", {})
            if tex.get("m_TextureFormat") != 1:
                return None
            width, height = tex["m_Width"], tex["m_Height"]
            pixels = bytes.fromhex(str(tex.get("_typelessdata", "")))
            if not 0 < width * height <= len(pixels):
                return None
            image = Image.frombytes("L", (width, height), pixels).transpose(
                Image.Transpose.FLIP_TOP_BOTTOM
            )
            glyphs = {
                g["m_Index"]: g
                for g in data["m_GlyphTable"]
                if g.get("m_AtlasIndex", 0) == 0
            }
            chars = {
                c["m_Unicode"]: glyphs[c["m_GlyphIndex"]]
                for c in data["m_CharacterTable"]
                if c["m_GlyphIndex"] in glyphs
            }
            face = data["m_FaceInfo"]
            point = face["m_PointSize"]
            return Atlas(
                image,
                chars,
                point,
                data["m_AtlasPadding"],
                (face["m_AscentLine"] + face["m_DescentLine"]) / (2 * point),
            )
    return None
