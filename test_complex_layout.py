import unittest
from unittest.mock import patch
from PIL import ImageFont
from offline_text import measure_lines
from offline_glyphs import shape_policy


class Complex(unittest.TestCase):
    def test_whole_arabic_prefix_measurement(self):
        class Face:
            layout_engine = ImageFont.Layout.RAQM
            size = 20
            calls = []

            def getlength(self, text, **options):
                if options:
                    self.calls.append((text, options))
                    return len(text) * 5
                return len(text) * 12

        face = Face()
        data = dict(
            m_fontSize=20,
            m_text="سلام سلام",
            m_isRightToLeftText=1,
            _preview_style=dict(shaping={"language": "ar"}),
        )
        with patch("offline_text.font_for", return_value=face):
            _, _, lines, widths = measure_lines(data, 21, 1, None, [], "Label")
            self.assertEqual(widths, [20, 20])
            self.assertEqual(lines[1].first_character, 5)
        self.assertIn(("سلام", dict(language="ar", direction="rtl")), face.calls)
        self.assertEqual(shape_policy(data)["direction"], "rtl")

    def test_opt_out(self):
        notes = []
        measure_lines(
            dict(m_text="مرحبا", _preview_style={"shaping": {"enabled": False}}),
            500,
            1,
            None,
            notes,
            "Label",
        )
        self.assertTrue(any("disabled by project" in message for message in notes))
