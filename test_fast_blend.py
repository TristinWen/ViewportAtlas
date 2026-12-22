import unittest
from PIL import Image
import numpy as np
from offline_blend import linear_over, reference_over


class ExactBlend(unittest.TestCase):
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
