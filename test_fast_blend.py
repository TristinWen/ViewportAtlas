import unittest
from PIL import Image
import numpy as np
from offline_blend import linear_over, reference_over


class ExactBlend(unittest.TestCase):
    def test_solid_partial_region(self):
        from offline_blend import over

        for alpha in (0, 110, 255):
            for opaque in (True, False):
                src = Image.new("RGBA", (320, 270), (10, 244, 124, alpha))
                dst = Image.new(
                    "RGBA", (328, 300), (77, 111, 190, 255 if opaque else 110)
                )
                expected = dst.copy()
                region = (8, 6, 310, 256)
                box = (5, 8, 307, 258)
                expected.paste(reference_over(src.crop(region), dst.crop(box)), box)
                over(dst, src, box[:2], region, True)
                self.assertEqual(dst.tobytes(), expected.tobytes())

    def test_mostly_opaque_and_mostly_clear_tiles(self):
        rng = np.random.default_rng(878)
        for alpha in (0, 255):
            raw = rng.integers(0, 256, (128, 541, 4), dtype=np.uint8)
            raw[:, :, 3] = alpha
            raw[:, ::19, 3] = 255 - alpha
            raw[:, ::11, 3] = 161
            overlay = Image.fromarray(raw)
            bg = Image.new("RGBA", overlay.size, (128, 112, 92, 255))
            self.assertEqual(
                linear_over(overlay, bg).tobytes(),
                reference_over(overlay, bg).tobytes(),
            )

    def test_pixels(self):
        rng = np.random.default_rng(321)
        for opaque in (True, False):
            for size in [(3, 9), (128, 611), (16, 600)]:
                bg = rng.integers(0, 256, (*size, 4), dtype=np.uint8)
                if opaque:
                    bg[:, :, 3] = 255
                dst = Image.fromarray(bg)
                for src in (
                    Image.new("RGBA", dst.size, (22, 57, 188, 220)),
                    Image.fromarray(rng.integers(0, 256, bg.shape, dtype=np.uint8)),
                ):
                    self.assertTrue(
                        linear_over(src, dst).tobytes()
                        == reference_over(src, dst).tobytes()
                    )
