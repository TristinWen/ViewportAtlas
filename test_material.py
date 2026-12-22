import tempfile
import unittest
from pathlib import Path

from PIL import Image

from offline_ui import Preview
from test_offline import CARD


class MaterialTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        assets = self.root / "Assets"
        assets.mkdir()
        self.host = assets / "Card.prefab"
        self.host.write_text(
            CARD + "  m_Material: {fileID: 2100000, guid: " + "a" * 32 + "}\n"
        )
        self.mat = assets / "Example.mat"
        self.mat.with_suffix(".mat.meta").write_text("guid: " + "a" * 32)
        mask = assets / "Alpha.png"
        mask.with_suffix(".png.meta").write_text("guid: " + "b" * 32)
        Image.new("RGBA", (4, 4), (255, 255, 255, 128)).save(mask)
        self.mat.write_text("""%YAML 1.1
--- !u!114 &4
MonoBehaviour:
  m_Name: Ignored
--- !u!21 &2100000
Material:
  m_SavedProperties:
    m_Colors:
    - _Color: {r: 0.5, g: 1, b: 1, a: 1}
    m_TexEnvs:
    - _MaskTex:
        m_Texture: {fileID: 2800000, guid: bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb, type: 3}
""")

    def test_mask_and_color(self):
        p = Preview(self.root, self.host)
        image, warnings, _ = p.draw(100, 60)
        self.assertEqual(image.getpixel((52, 24)), (128, 0, 0, 128))
        self.assertEqual(len(p.index.materials), 1)
        self.assertTrue(any("Approximate" in msg for msg in warnings))

    def test_unavailable_texture(self):
        self.mat.write_text(self.mat.read_text().replace("b" * 32, "c" * 32))
        p = Preview(self.root, self.host)
        self.assertTrue(any("Missing material texture" in msg for msg in p.warnings))
        self.assertEqual(p.draw(100, 60)[0].getpixel((52, 24))[3], 255)

    def test_unknown_shader_binary(self):
        self.mat.write_bytes(b"\xff\x00")
        p = Preview(self.root, self.host)
        self.assertTrue(any("Unsupported material" in msg for msg in p.warnings))
