from PIL import Image
from offline_sprite import sliced, texture
import unittest, tempfile
from pathlib import Path


class TileTests(unittest.TestCase):
    def test_repeat_interior(self):
        src = Image.new("RGBA", (4, 3))
        for x in range(4):
            for y in range(3):
                src.putpixel((x, y), (x, y, 0, 255))
        im = sliced(src, (7, 5), [1] * 4, 1, False, tiled=True)
        self.assertEqual(
            [im.getpixel((x, 0))[0] for x in range(7)], [0, 1, 2, 1, 2, 1, 3]
        )
        self.assertEqual(im.getpixel((2, 2))[3], 0)
        self.assertEqual(im.getpixel((6, 4)), (3, 2, 0, 255))

    def test_preserve_aspect_bottom(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "tex.png"
            Image.new("RGB", (4, 2), "red").save(f)
            self.assertEqual(
                texture(
                    f, (8, 8), dict(m_PreserveAspect=1), 1, [], "", dict(x=0, y=0)
                ).getbbox(),
                (0, 4, 8, 8),
            )

    def test_preferred_width_uses_ppu(self):
        from offline_sprite import preferred_image

        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "icon.png"
            Image.new("RGB", (144, 96)).save(p)
            Path(str(p) + ".meta").write_text("spritePixelsToUnits: 200")
            rect = dict(m_SizeDelta=dict(x=0, y=48))
            self.assertEqual(
                preferred_image(p, {}, rect, {}, {}, 100), {"m_PreferredWidth": 72}
            )
            self.assertEqual(
                preferred_image(p, {}, rect, {"m_PreferredWidth": 15}, {}, 100),
                {"m_PreferredWidth": 15},
            )

    def test_mutations_do_not_escape_cache(self):
        from offline_assets import AssetIndex
        from offline_sprite import sampled_texture

        with tempfile.TemporaryDirectory() as d:
            index = AssetIndex(Path(d))
            block = "Item: {x: 3}"
            index.parse_block(block)["Item"]["x"] = 4
            self.assertEqual(index.parse_block(block)["Item"]["x"], 3)
            p = Path(d) / "test.png"
            Image.new("RGBA", (2, 2), "red").save(p)
            args = (index, p, (4, 4), {}, 1, [], "", dict(x=0.5, y=0.5), 100)
            sampled_texture(*args).putalpha(0)
            self.assertEqual(sampled_texture(*args).getpixel((0, 0)), (255, 0, 0, 255))
            self.assertEqual(index.sample_bytes, 64)
