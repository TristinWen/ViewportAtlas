import tempfile
import unittest
from pathlib import Path
from PIL import Image
from offline_assets import AssetIndex
from offline_text import paint_text


class Inline(unittest.TestCase):
    def test_project_sprite_by_index_and_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "Assets"
            folder.mkdir()
            sheet = Image.new("RGB", (8, 4), "green")
            sheet.paste("red", (4, 0, 8, 4))
            sheet.save(folder / "icons.png")
            (folder / "icons.png.meta").write_text("guid: " + "b" * 32)
            (folder / "icons.asset.meta").write_text("guid: " + "a" * 32)
            (folder / "icons.asset").write_text("""--- !u!114 &3
MonoBehaviour:
  spriteSheet: {fileID: 2800000, guid: bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb}
  m_SpriteCharacterTable: [{m_Name: heart, m_GlyphIndex: 7}]
  m_SpriteGlyphTable:
  - m_Index: 7
    m_GlyphRect: {m_X: 4, m_Y: 0, m_Width: 4, m_Height: 4}
    m_Metrics: {m_HorizontalAdvance: 5, m_Height: 4}
""")
            data = dict(
                m_text='<sprite name="heart"><sprite=0>',
                m_spriteAsset=dict(guid="a" * 32),
                m_fontSize=16,
            )
            data["_preview_style"] = AssetIndex(tmp).text_style(data)
            node = {}
            img = paint_text(data, (50, 20), 1, None, [], "", diagnostics=node)
            self.assertEqual(node["tmp"]["lineMetrics"][0]["advance"], 40)
            self.assertEqual(img.getpixel((23, 3)), (255, 0, 0, 255))
            self.assertFalse(img.getpixel((18, 3))[3])
