import tempfile
import unittest
from pathlib import Path
from PIL import Image
from offline_assets import AssetIndex
from offline_sprite import sampled_texture


class Indirect(unittest.TestCase):
    def test_explicit_render_key_and_tight_geometry(self):
        with tempfile.TemporaryDirectory() as tmp:
            assets = Path(tmp) / "Assets"
            assets.mkdir()
            Image.new("RGBA", (8, 8), "red").save(assets / "Grid.png")
            (assets / "Grid.png.meta").write_text("guid: " + "a" * 32)
            atlas = assets / "Grid.spriteatlas"
            Path(str(atlas) + ".meta").write_text("guid: " + "b" * 32)
            atlas.write_text("""--- !u!687078895 &7
SpriteAtlas:
  m_RenderDataMap:
  - first: {first: shape, second: 1}
    second:
      texture: {fileID: 2800000, guid: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa}
      textureRect: {x: 0, y: 0, width: 8, height: 8}
      settingsRaw: 1
""")
            sprite = assets / "Shape.asset"
            sprite.write_text("""--- !u!213 &22
Sprite:
  m_SpriteAtlas: {fileID: 7, guid: bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb}
  m_RenderDataKey: {first: shape, second: 1}
  m_Rect: {width: 8, height: 8}
  m_PixelsToUnits: 1
  m_RD:
    vertices:
    - pos: {x: -4, y: -4}
    - pos: {x: 4, y: -4}
    - pos: {x: -4, y: 4}
    indices: [0, 1, 2]
""")
            idx = AssetIndex(tmp)

            def render():
                return sampled_texture(
                    idx,
                    sprite,
                    (8, 8),
                    dict(m_Sprite=dict(fileID=22)),
                    1,
                    [],
                    "",
                    dict(x=0, y=0),
                    100,
                )

            result = render()
            self.assertEqual(result.getpixel((1, 6))[3], 255)
            self.assertEqual(result.getpixel((6, 1))[3], 0)
            self.assertEqual(idx.texture_info[sprite]["packingMode"], "tight")
            idx.dependencies.clear()
            render()
            self.assertIn(atlas.resolve(), idx.dependencies)
            sprite.write_text(sprite.read_text().replace("second: 1", "second: 2"))
            idx = AssetIndex(tmp)
            self.assertIsNone(render().getbbox())
            self.assertIn("render key", idx.texture_info[sprite]["unresolved"])
