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
