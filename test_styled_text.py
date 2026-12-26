import tempfile
import unittest
from pathlib import Path

from PIL import Image, features

from offline_text import measure_lines, paint_text


class StyledText(unittest.TestCase):
    def test_style_stack(self):
        data = dict(
            m_text="A<size=150%><b>B<sub>C</sub></b></size>D<cspace=2>E</cspace><custom>F",
            m_fontSize=20,
        )
        notes = []
        _, _, lines, _ = measure_lines(data, 512, 1, None, notes, "Label")
        glyphs = [c for c, *_ in lines[0]]
        self.assertEqual("".join(glyphs), "ABCDEF")
        self.assertEqual([c.size for c in glyphs], [20, 30, 18, 20, 20, 20])
        self.assertEqual(
            [c.heavy for c in glyphs], [False, True, True, False, False, False]
        )
        self.assertGreater(glyphs[2].shift, 0)
        self.assertTrue(any("ignored rich text tag at" in note for note in notes))

    def test_sprite(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "star.png"
            Image.new("RGBA", (6, 6), "red").save(path)
            data = dict(
                m_text='<sprite name="star">',
                m_fontSize=16,
                _preview_style=dict(inline={"star": path}),
            )
            image = paint_text(data, (40, 24), 1, None, [], "")
            self.assertEqual(image.getpixel((8, 8)), (255, 0, 0, 255))

    def test_shaping_is_optional(self):
        warnings = []
        paint_text(
            dict(m_text="مرحبا 123", m_fontSize=18),
            (200, 56),
            1,
            None,
            warnings,
            "Title",
        )
        if not features.check_feature("raqm"):
            self.assertTrue(any("RAQM" in note for note in warnings))

    def test_visual_effects_keep_advance(self):
        plain = dict(m_text="BASE", m_fontSize=20)
        record = {}
        normal = paint_text(plain, (128, 48), 1, None, [], "", diagnostics=record)
        before = record["tmp"]["lineMetrics"][0]["advance"]
        styled = plain | dict(
            m_fontStyle=2 | 4 | 64, _preview_style={"outline": ((255, 0, 0, 255), 0.1)}
        )
        image = paint_text(styled, (128, 48), 1, None, [], "", diagnostics=record)
        self.assertNotEqual(normal.tobytes(), image.tobytes())
        self.assertEqual(before, record["tmp"]["lineMetrics"][0]["advance"])
        self.assertTrue(record["tmp"]["lineMetrics"][0]["inkBounds"])
        self.assertEqual(
            record["tmp"]["paintEffects"], ["italic", "underline", "strike", "outline"]
        )

    def test_static_kerning(self):
        from offline_atlas import Atlas

        glyph = {"m_Index": 1, "m_Metrics": {"m_HorizontalAdvance": 10}}
        atlas = Atlas(Image.new("L", (4, 4)), {65: glyph}, 10, 0, 0, pairs={(1, 1): -2})
        data = dict(
            m_fontSize=10,
            m_text="AA",
            _preview_style={"atlas": atlas},
            m_enableKerning=True,
        )
        self.assertEqual(measure_lines(data, 18, 1, None, [], "")[3], [18])
        self.assertEqual(measure_lines(data, 17, 1, None, [], "")[3], [10, 10])
