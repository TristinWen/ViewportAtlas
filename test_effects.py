import unittest
from PIL import Image
from offline_effects import rect_clip, effect_layers, OUTLINE


class EffectTests(unittest.TestCase):
    def test_soft_padding(self):
        box, edge = rect_clip(
            [0, 0, 20, 20],
            (0, 0, 20, 20),
            dict(m_Padding=dict(x=2, w=3), m_Softness=dict(x=4)),
            1,
        )
        self.assertEqual(box, (2, 3, 20, 20))
        self.assertLess(edge[0].getpixel((0, 0)), edge[0].getpixel((6, 0)))

    def test_outline(self):
        layers = list(
            effect_layers(
                Image.new("RGBA", (5, 5), "red"),
                dict(
                    m_EffectDistance=dict(x=1, y=1),
                    m_Script=dict(guid=OUTLINE),
                    m_EffectColor=dict(r=0, g=0, b=0, a=0.5),
                ),
                2,
            )
        )
        self.assertEqual(len(layers), 4)
        self.assertEqual(layers[0][1:], (2, -2))
