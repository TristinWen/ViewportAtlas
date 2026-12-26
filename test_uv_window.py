from PIL import Image
import unittest
from offline_sprite import sample_uv
import numpy as np


class ViewportSampling(unittest.TestCase):
    def test_crop_matches_full_render_and_taps(self):
        source = Image.fromarray(
            np.random.default_rng(42).integers(0, 256, (47, 33, 4), dtype=np.uint8)
        )
        pars = dict(x=-0.2, y=0.73, width=1.79, height=-0.81)
        crop = (222, 23, 407, 491)
        for address in range(4):
            for mode in [Image.Resampling.NEAREST, Image.Resampling.BILINEAR]:
                args = (source, (701, 513), pars, (address, address), mode)
                self.assertEqual(
                    sample_uv(*args).crop(crop).tobytes(),
                    sample_uv(*args, window=crop).tobytes(),
                )
