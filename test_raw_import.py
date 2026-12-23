import unittest, tempfile
from pathlib import Path
from PIL import Image
from offline_sprite import raw_import


class RawImportTests(unittest.TestCase):
    def test_default_limit_and_point(self):
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "a.png"
            Path(str(png) + ".meta").write_text("""TextureImporter:
  filterMode: 0
  maxTextureSize: 64
  platformSettings:
  - serializedVersion: 3
    buildTarget: DefaultTexturePlatform
    maxTextureSize: 16
  - serializedVersion: 3
    buildTarget: Android
    maxTextureSize: 32
""")
            src, mode = raw_import(Image.new("RGBA", (30, 40)), png)
            self.assertEqual(src.size, (12, 16))
            self.assertEqual(mode, Image.Resampling.NEAREST)

    def test_straight_alpha(self):
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "gradient.png"
            Path(str(png) + ".meta").write_text(
                "TextureImporter:\n  alphaIsTransparency: 0\n  maxTextureSize: 1\n"
            )
            image = Image.new("RGBA", (2, 1), (255, 0, 0, 0))
            image.putpixel((1, 0), (0, 0, 255, 255))
            scaled, _ = raw_import(image, png)
            self.assertEqual(scaled.getpixel((0, 0)), (128, 0, 128, 128))
