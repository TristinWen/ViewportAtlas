import unittest
import tempfile
from pathlib import Path
from PIL import Image
from offline_sprite import raw_import


class Profiles(unittest.TestCase):
    def test_platform_limits_override_importer_and_npot(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "icon.png"
            Path(str(file) + ".meta").write_text("""TextureImporter:
  nPOTScale: 2
  platformSettings:
  - serializedVersion: 3
    buildTarget: DefaultTexturePlatform
    maxTextureSize: 16
  - serializedVersion: 3
    buildTarget: Android
    overridden: 1
    maxTextureSize: 4
    textureFormat: 48
    textureCompression: 1
    compressionQuality: 77
    crunchedCompression: 1
""")
            src = Image.new("RGBA", (9, 7), "white")
            profile = {}
            self.assertEqual(raw_import(src, file, "Android", profile)[0].size, (4, 2))
            self.assertEqual(
                profile["compressionSettings"],
                dict(format=48, mode=1, quality=77, crunch=True),
            )
            self.assertEqual(profile["sourceSize"], (9, 7))
            self.assertEqual(profile["importedSize"], (4, 2))
            fallback = {}
            self.assertEqual(
                raw_import(src, file, "Standalone", fallback)[0].size, (16, 8)
            )
            self.assertEqual(fallback["platform"], "DefaultTexturePlatform")
            self.assertEqual(fallback["requestedPlatform"], "Standalone")
