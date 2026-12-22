import unittest

from offline_text import paint_text


class TextTests(unittest.TestCase):
    def test_color_and_alignment(self):
        data = dict(
            m_fontSize=24, m_text="<color=#FF0000>ABC</color>", m_HorizontalAlignment=4
        )
        warnings = []
        im = paint_text(data, (200, 60), 1, None, warnings, "Title")
        self.assertGreater(im.getbbox()[0], 100)
        self.assertIsNone(im.getchannel("G").getbbox())
        self.assertTrue(warnings)

    def test_legacy(self):
        im = paint_text(
            dict(m_Text="Legacy", m_FontData=dict(m_FontSize=16)),
            (120, 50),
            1,
            None,
            [],
            "Label",
        )
        self.assertTrue(im.getbbox())

    def test_preferred_width_keeps_center(self):
        from offline_text import fit_text

        box = fit_text(
            dict(m_text="0", m_fontSize=20),
            (30, 5, 0, 25),
            dict(x=0.5, y=0.5),
            dict(m_HorizontalFit=2),
            1,
            None,
            [],
            "Score",
        )
        self.assertGreater(box[2], 0)
        self.assertEqual(box[0] + box[2] / 2, 30)
