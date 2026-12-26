import tempfile
import unittest
from pathlib import Path

from PIL import Image

from offline_blend import over
from offline_material import properties
from offline_sprite import cuts, mesh_clip, raw_import, sample_uv, sliced


class Sampling(unittest.TestCase):
    def setUp(self):
        self.source = Image.new("RGBA", (2, 1), "red")
        self.source.putpixel((1, 0), (0, 0, 255, 255))

    def test_boundary_and_mirror(self):
        uv = dict(x=-0.5, y=0, width=2, height=1)
        for mode, reds in [
            (0, [0, 255, 0, 255]),
            (1, [255, 255, 0, 0]),
            (2, [255, 255, 0, 0]),
        ]:
            image = sample_uv(self.source, (4, 1), uv, (mode, 0))
            self.assertEqual(list(image.getchannel("R").tobytes()), reds)
        uv.update(x=1, width=-1)
        self.assertEqual(
            sample_uv(self.source, (2, 1), uv).getpixel((0, 0)), (0, 0, 255, 255)
        )
        uv.update(x=0, width=0)
        bilinear = Image.Resampling.BILINEAR
        self.assertEqual(
            sample_uv(self.source, (1, 1), uv, (0, 0), bilinear).getpixel((0, 0)),
            (128, 0, 128, 255),
        )
        self.assertEqual(
            sample_uv(self.source, (1, 1), uv, (1, 0), bilinear).getpixel((0, 0)),
            (255, 0, 0, 255),
        )

    def test_platform_and_material(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.tga"
            self.source.save(path)
            Path(str(path) + ".meta").write_text("""TextureImporter:
  filterMode: 0
  platformSettings:
  - serializedVersion: 3
    buildTarget: Android
    overridden: 1
    maxTextureSize: 1
    textureCompression: 1
""")
            info = {}
            image, _ = raw_import(self.source, path, "Android", info)
            self.assertEqual((info["sourceSize"], image.size), ((2, 1), (1, 1)))
            self.assertIn("compression", info)
            binding = dict(
                m_Texture=dict(guid="a", fileID=1),
                m_Scale=dict(x=-1, y=1),
                m_Offset=dict(x=1, y=0),
            )
            material = properties(
                {"a": path},
                dict(
                    m_SavedProperties=dict(
                        m_TexEnvs=[dict(_MainTex=binding)], m_Floats=[dict(_Custom=3)]
                    )
                ),
            )
            self.assertEqual(
                material.apply(self.source).getpixel((0, 0)), (0, 0, 255, 255)
            )
            self.assertIn("_Custom", str(material.warnings))

    def test_small_slice_and_polygon(self):
        self.assertEqual(cuts(3, 2, 2, 1), [0, 2, 2, 3])
        image = Image.new("RGBA", (8, 8), "white")
        self.assertEqual(
            sliced(image, (3, 3), (4, 3, 2, 1), 2, True, True)
            .getchannel("A")
            .getextrema(),
            (255, 255),
        )
        self.assertTrue(
            mesh_clip(image, [[dict(x=-4, y=4), dict(x=4, y=4), dict(x=-4, y=-4)]])
        )
        self.assertEqual(image.getpixel((7, 7))[3], 0)

    def test_transparent_gradient(self):
        source = Image.new("RGBA", (3, 1), "black")
        source.putalpha(Image.frombytes("L", (3, 1), bytes([0, 128, 255])))
        for bg in (16, 240):
            for linear in (False, True):
                layer = Image.new("RGBA", (3, 1), (bg, bg, bg, 255))
                over(layer, source, (0, 0), (0, 0, 3, 1), linear)
                self.assertEqual(layer.getpixel((0, 0))[0], bg)
                self.assertEqual(layer.getpixel((2, 0))[0], 0)
                self.assertEqual(layer.getchannel("A").getextrema(), (255, 255))
                mid = layer.getpixel((1, 0))[0]
                self.assertAlmostEqual(
                    mid, ((9 if bg == 16 else 176) if linear else bg // 2), delta=1
                )
