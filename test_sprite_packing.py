import tempfile
import unittest
from pathlib import Path

from PIL import Image

from offline_assets import AssetIndex
from offline_sprite import preferred_image, sampled_texture

SPRITE = """--- !u!213 &21300000
Sprite:
  m_Rect: {x: 0, y: 0, width: 6, height: 4}
  m_PixelsToUnits: 50
  m_RD:
    texture: {fileID: 2800000, guid: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa}
    textureRect: {x: 2, y: 1, width: 2, height: 3}
    textureRectOffset: {x: 1, y: 1}
    settingsRaw: 19
"""


class Packing(unittest.TestCase):
    def test_orientation_trim_and_cache_dependency(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "Assets"
            folder.mkdir()
            texture = folder / "Icons.png"
            Path(str(texture) + ".meta").write_text("guid: " + "a" * 32)
            sprite = folder / "Icon.asset"
            sprite.write_text(SPRITE)
            atlas = Image.new("RGBA", (7, 6), "green")
            atlas.paste("red", (2, 2, 4, 3))
            atlas.paste("blue", (2, 3, 4, 5))
            atlas.save(texture)
            data = dict(m_Sprite=dict(fileID=21300000))
            index = AssetIndex(tmp)
            warnings = []

            def sample():
                return sampled_texture(
                    index,
                    sprite,
                    (6, 4),
                    data,
                    1,
                    warnings,
                    "Badge",
                    dict(x=0.5, y=0.5),
                    100,
                )

            result = sample()
            self.assertFalse(warnings)
            self.assertEqual(result.getbbox(), (1, 1, 4, 3))
            self.assertEqual(result.getpixel((1, 1)), (255, 0, 0, 255))
            self.assertEqual(result.getpixel((3, 1)), (0, 0, 255, 255))
            self.assertEqual(index.texture_info[sprite]["packingRotation"], 4)
            index.dependencies.clear()
            self.assertEqual(sample().tobytes(), result.tobytes())
            self.assertIn(texture.resolve(), index.dependencies)
            preferred = preferred_image(
                sprite, data, dict(m_SizeDelta=dict(x=0, y=0)), {}, {}, 100
            )
            self.assertEqual(preferred, dict(m_PreferredWidth=12, m_PreferredHeight=8))
            sprite.write_text(SPRITE.replace("Raw: 19", "Raw: 63"))
            index = AssetIndex(tmp)
            self.assertIsNone(sample().getbbox())
            self.assertIn("unsupported atlas packing rotation", warnings[0])
