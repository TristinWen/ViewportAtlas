import tempfile
import unittest
from pathlib import Path

from PIL import Image
from offline_atlas import load_atlas

FONT = """--- !u!114 &2
MonoBehaviour:
  m_AtlasPopulationMode: 0
  m_AtlasPadding: 0
  m_AtlasTextures: [{fileID: 4}, {fileID: 3}]
  m_FaceInfo: {m_PointSize: 12, m_AscentLine: 10, m_DescentLine: -2}
  m_CharacterTable: [{m_Unicode: 65, m_GlyphIndex: 1}]
  m_GlyphTable:
  - m_Index: 1
    m_AtlasIndex: 1
    m_GlyphRect: {m_X: 1, m_Y: 0, m_Width: 1, m_Height: 1}
    m_Metrics: {m_HorizontalAdvance: 7, m_HorizontalBearingX: 1, m_HorizontalBearingY: 1}
--- !u!28 &3
Texture2D:
  m_Width: 2
  m_Height: 2
  m_TextureFormat: 1
  _typelessdata: 00990000
--- !u!28 &4
Texture2D:
  m_Width: 2
  m_Height: 2
  m_TextureFormat: 4
  _typelessdata: 00000000
"""


class MultiPage(unittest.TestCase):
    def test_reordered_pages_with_partial_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Chart.asset"
            path.write_text(FONT)
            warnings = []
            atlas = load_atlas(path, warnings)
            self.assertIn("page 0", warnings[0])
            self.assertEqual(atlas.advance("A", 24), 14)
            self.assertIsNone(atlas.advance("Á", 24))
            im = Image.new("RGBA", (10, 10))
            self.assertTrue(atlas.paint(im, "A", 1, 4, 12, (255, 255, 255, 255)))
            self.assertEqual(im.getpixel((2, 3))[3], 153)
