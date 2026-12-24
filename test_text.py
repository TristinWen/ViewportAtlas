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

    def test_dynamic_tmp_uses_design_advances(self):
        from unittest.mock import patch, Mock
        from offline_text import measure_lines

        def font(size, *args):
            f = Mock(path="source.ttf", size=size)
            f.getlength.return_value = round(size * 0.984)
            return f

        with patch("offline_text.font_for", side_effect=font):
            data = dict(
                m_fontSize=35,
                m_text="A" * 17,
                _preview_style=dict(font="source.ttf", units=1000),
            )
            self.assertAlmostEqual(
                measure_lines(data, 600, 1, None, [], "")[3][0], 585.48
            )

    def test_tmp_overflow_preserves_lines_outside_centered_rect(self):
        data = dict(
            m_text="ABC\nXYZ",
            m_fontSize=24,
            m_VerticalAlignment=512,
            m_HorizontalAlignment=2,
            m_enableWordWrapping=0,
        )

        def draw(mode):
            return paint_text(
                dict(data, m_overflowMode=mode),
                (24, 24),
                1,
                None,
                [],
                "",
                positioned=True,
            )

        image, x, y = draw(0)
        left, top, right, bottom = image.getbbox()
        self.assertLess(top + y, 0)
        self.assertGreater(bottom + y, 24)
        self.assertLess(x, 0)
        self.assertEqual(draw(3)[1:], (0, 0))

    def test_wrap_moves_complete_english_word_and_splits_long_tokens(self):
        from offline_text import measure_lines

        def split(value, w):
            _, _, lines, widths = measure_lines(
                dict(m_text=value, m_fontSize=20), w, 1, None, [], ""
            )
            return ["".join(c for c, *_ in line) for line in lines], widths

        width = split("AAA A", 999)[1][0] + 0.1
        self.assertEqual(
            split("AAA <color=#FF0000>A</color>AA", width)[0], ["AAA", "AAA"]
        )
        self.assertGreater(len(split("A" * 15, width)[0]), 1)
        self.assertEqual(split("AAA\nAAA", width)[0], ["AAA", "AAA"])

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

    def test_tmp_material_requires_active_underlay_keyword(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from offline_text import resolve_style

        with TemporaryDirectory() as tmp:
            asset = Path(tmp) / "example.asset"
            font = Path(tmp) / "example.ttf"
            guid = "b" * 32
            index = {"asset": asset, guid: font}
            text = (
                "m_SourceFontFileGUID: "
                + guid
                + "\nm_PointSize: 100\nm_AscentLine: 85\nm_DescentLine: -15\n"
                "_UnderlayColor: {r: 0, g: 0, b: 0, a: 1}\n_UnderlayDilate: 1\n"
            )
            asset.write_text(text)
            style = resolve_style(index, "asset", "asset")
            self.assertEqual(style["font"], str(font))
            self.assertAlmostEqual(style["baseline"], 0.35)
            self.assertNotIn("shadow", style)
            asset.write_text("m_ValidKeywords:\n  - UNDERLAY_ON\n" + text)
            self.assertIn("shadow", resolve_style(index, "asset", "asset"))

    def test_autosize_and_ellipsis(self):
        from offline_text import layout_text

        data = dict(
            m_fontSize=40,
            m_enableAutoSizing=1,
            m_fontSizeMin=14,
            m_fontSizeMax=40,
            m_text="WWWWWWWW",
            m_overflowMode=1,
            m_enableWordWrapping=False,
        )
        _, px, lines, lengths, _ = layout_text(data, 58, 24, 1, None, [], "title")
        self.assertEqual(px, 14)
        self.assertEqual(lines[0][-1][0], "…")
        self.assertLessEqual(lengths[0], 58)

    def test_text_alignment(self):
        from offline_text import alignment

        self.assertEqual(alignment({"m_FontData": {"m_Alignment": 6}}), (0, 1))
        self.assertEqual(
            alignment({"m_HorizontalAlignment": 4, "m_VerticalAlignment": 512}),
            (1, 0.5),
        )

    def test_face_tint_and_vertical_truncation(self):
        data = dict(
            m_fontSize=18, m_text="abc", _preview_style={"face": (255, 0, 0, 255)}
        )
        im = paint_text(data, (120, 60), 1, None, [], "label")
        self.assertTrue(im.getbbox())
        self.assertFalse(im.getchannel("G").getbbox())
        self.assertFalse(
            paint_text(
                dict(m_Text="X", m_FontData={"m_FontSize": 32}),
                (120, 5),
                1,
                None,
                [],
                "label",
            ).getbbox()
        )


class PrecisionTests(unittest.TestCase):
    def test_fractional_metrics_and_overflow(self):
        from offline_text import layout_text
        from unittest.mock import Mock

        atlas = Mock()
        atlas.advance.side_effect = lambda c, px: px
        data = dict(
            m_text="AB",
            m_fontSize=20.2,
            m_enableWordWrapping=0,
            _preview_style=dict(atlas=atlas),
        )
        node = {}
        result = layout_text(data, 40, 24, 1, None, [], "title", node)
        self.assertAlmostEqual(result[3][0], 40.4)
        self.assertAlmostEqual(result[4], 24.24)
        self.assertFalse(node["tmp"]["overflow"])
        layout_text(data, 37, 24, 1, None, [], "title", node)
        self.assertTrue(node["tmp"]["overflow"])

    def test_terminal_linefeed_and_subpixel_overflow(self):
        from offline_text import layout_text

        node = {}
        for text, lines, height, flag in [
            ("OK\n", 1, 48, False),
            ("OK", 1, 47.01, True),
            ("OK\n\n", 2, 48, True),
        ]:
            layout_text(
                dict(m_text=text, m_fontSize=48),
                200,
                48,
                1,
                None,
                [],
                "a",
                node,
                height,
            )
            self.assertEqual(
                (node["tmp"]["lines"], node["tmp"]["overflowFlag"]), (lines, flag)
            )
