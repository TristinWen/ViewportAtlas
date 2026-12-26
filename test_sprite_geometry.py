import tempfile
import unittest
from pathlib import Path

from PIL import Image

from offline_sprite import texture, triangle_geometry


class SpriteGeometry(unittest.TestCase):
    def test_region_geometry_only_applies_to_simple_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "icon.png"
            Image.new("RGBA", (12, 6), (1, 2, 3, 127)).save(path)
            meta = Path(str(path) + ".meta")
            meta.write_text("""TextureImporter:
  spriteSheet:
    sprites:
    - internalID: 52
      name: A
      rect: {x: 6, y: 0, width: 6, height: 6}
      vertices: [{x: 0, y: 0}, {x: 6, y: 0}, {x: 0, y: 6}]
      indices: 000000000100000002000000
""")
            data = dict(m_Sprite=dict(fileID=52), m_UseSpriteMesh=1)
            info = {}
            warnings = []
            image = texture(path, (18, 12), data, 1, warnings, "Icon", info=info)
            self.assertEqual(image.getpixel((2, 9))[3], 127)
            self.assertEqual(image.getpixel((16, 1))[3], 0)
            self.assertEqual(info["geometry"], "sprite triangles")
            self.assertEqual(info["triangleCount"], 1)
            self.assertFalse(warnings)
            for ordinary in (dict(data, m_UseSpriteMesh=0), dict(data, m_Type=3)):
                image = texture(path, (18, 12), ordinary, 1, [], "Icon")
                self.assertEqual(image.getpixel((16, 1))[3], 127)
            meta.write_text(meta.read_text().replace("02000000", "04000000"))
            image = texture(path, (18, 12), data, 1, warnings, "Icon", info=info)
            self.assertEqual(info["geometry"], "rectangle approximation")
            self.assertTrue(warnings)
            self.assertEqual(image.getpixel((16, 1))[3], 127)

    def test_multiple_triangles(self):
        vertices = [dict(x=x, y=y) for x, y in [(0, 0), (10, 0), (10, 8), (0, 8)]]
        self.assertEqual(
            len(
                triangle_geometry(
                    dict(vertices=vertices, indices=[0, 1, 2, 0, 2, 3]), (10, 8)
                )
            ),
            2,
        )
        short = dict(vertices=vertices, indices="000001000200000002000300")
        self.assertEqual(len(triangle_geometry(short, (10, 8))), 2)
        for indices in ([0, 1], [0, 1, -1], [2, 2, 2], None):
            self.assertIsNone(
                triangle_geometry(dict(vertices=vertices, indices=indices), (10, 8))
            )
