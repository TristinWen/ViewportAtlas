"""Inspect only the fill region. No full-frame scores can hide an empty wedge."""

import unittest
from PIL import Image
from offline_sprite import fill_image


class FillMatrix(unittest.TestCase):
    def test_fill(self):
        for method in range(5):
            for origin in range(2 if method < 2 else 4):
                for clockwise in (0, 1):
                    for dims in ((48, 48), (96, 36)):
                        with self.subTest(
                            method=method, origin=origin, clockwise=clockwise, dims=dims
                        ):
                            areas = []
                            for amount in (0, 0.25, 0.5, 0.99, 1):
                                layer = Image.new("RGBA", dims, "white")
                                mask = fill_image(
                                    layer,
                                    dict(
                                        m_FillAmount=amount,
                                        m_FillMethod=method,
                                        m_FillClockwise=clockwise,
                                        m_FillOrigin=origin,
                                    ),
                                ).getchannel("A")
                                areas.append(
                                    sum(mask.tobytes()) / (255 * dims[0] * dims[1])
                                )
                                if amount == 0.25:
                                    # Sample an interior point on each side of the sweep.
                                    for direction in (0, 1):
                                        x, y = (
                                            ((0.1, 0.5), (0.9, 0.5)),
                                            ((0.5, 0.9), (0.5, 0.1)),
                                            ((0.7, 0.9), (0.1, 0.3)),
                                            ((0.85, 0.9), (0.15, 0.9)),
                                            ((0.75, 0.75), (0.25, 0.75)),
                                        )[method][direction]
                                        for _ in range(origin):
                                            if method < 2:
                                                x, y = 1 - x, 1 - y
                                            else:
                                                x, y = 1 - y, x
                                        inside = (
                                            not direction
                                            if method < 2
                                            else clockwise == direction
                                        )
                                        self.assertEqual(
                                            mask.getpixel(
                                                (int(x * dims[0]), int(y * dims[1]))
                                            )
                                            > 127,
                                            inside,
                                        )
                            self.assertEqual(areas[0], 0)
                            self.assertEqual(areas[-1], 1)
                            self.assertAlmostEqual(areas[2], 0.5, delta=0.025)
                            self.assertEqual(areas, sorted(areas))
                            self.assertGreater(areas[1], 0.10)
                            self.assertGreater(areas[3], 0.95)
