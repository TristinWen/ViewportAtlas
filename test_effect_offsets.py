import unittest
from PIL import Image
from offline_effects import effect_layers, OUTLINE


class OffsetTests(unittest.TestCase):
    def test_independent_alpha_and_mirrored_distance(self):
        effect = dict(
            m_Script=dict(guid=OUTLINE),
            m_EffectDistance=dict(x=2, y=3),
            m_EffectColor=dict(r=1, g=1, b=1, a=0.5),
        )
        source = Image.new("RGBA", (3, 1), (3, 4, 5, 128))
        source.putpixel((0, 0), (0, 0, 0, 0))
        offsets = []
        for img, x, y in effect_layers(source, effect, 1, (-2, 0, 0, 1)):
            offsets.append((x, y))
            self.assertEqual(img.getpixel((1, 0))[3], 64)
            img.putalpha(32)
        self.assertEqual(offsets, [(-4, -3), (-4, 3), (4, -3), (4, 3)])
        no_alpha = next(
            effect_layers(source, effect | dict(m_UseGraphicAlpha=False), 1)
        )[0]
        self.assertEqual(no_alpha.getpixel((0, 0))[3], 0)
        self.assertEqual(no_alpha.getpixel((1, 0))[3], 128)
