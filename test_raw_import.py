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
