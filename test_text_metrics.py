import unittest
from unittest.mock import Mock
from offline_text import fit_text, layout_text, paint_text


class TextMetrics(unittest.TestCase):
    def test_compress_and_overflow(self):
        atlas = Mock()
        atlas.advance.side_effect = lambda c, px: px / 2
        data = dict(
            m_text="1234",
            m_fontSize=20,
            m_enableWordWrapping=False,
            m_enableAutoSizing=True,
            m_fontSizeMin=18,
            m_fontSizeMax=20,
            m_charWidthMaxAdj=10,
            _preview_style=dict(atlas=atlas),
        )
        node = {}
        for width, ratio in ((40, 1), (39, 0.97), (36, 0.90)):
            result = layout_text(data, width, 24, 1, None, [], "", node)
            self.assertEqual(result[1], 20)
            self.assertEqual(node["tmp"]["widthScale"], ratio)
            self.assertFalse(node["tmp"]["truncated"])
        for mode in (0, 1, 3):
            layout_text(dict(data, m_overflowMode=mode), 18, 24, 1, None, [], "", node)
            details = node["tmp"]
            self.assertEqual(details["truncated"], mode != 0)
            self.assertEqual(details["ellipsis"], mode == 1)
            self.assertEqual(details["firstLostCluster"], {0: None, 1: 1, 3: 2}[mode])

    def test_mono_width_iteration_is_opt_in_and_depends_on_precision(self):
        atlas = Mock()
        atlas.advance.side_effect = lambda c, px: px / 2
        data = dict(
            m_text="1234",
            m_fontSize=20,
            m_enableAutoSizing=True,
            m_fontSizeMin=8,
            m_fontSizeMax=20,
            m_enableWordWrapping=True,
        )
        for mono, adj, width, height, stall in [
            (True, 8, 32, 24, True),
            (True, 6, 32, 24, True),
            (False, 8, 32, 24, False),
            (True, 5, 32, 24, False),
            (True, 8, 40, 12, False),
            (True, 8, 39, 24, False),
        ]:
            case = dict(
                data,
                m_charWidthMaxAdj=adj,
                _preview_style=dict(atlas=atlas, shaping=dict(monoAutoSize=mono)),
            )
            node = {}
            layout_text(case, width, height, 1, None, [], "", node)
            self.assertEqual(
                node["tmp"]["sizeReason"] == "width-iteration-limit", stall
            )
            if stall:
                self.assertEqual(node["fontSize"], 20)
                self.assertEqual(node["tmp"]["lines"], 2)
            if adj == 5:
                self.assertAlmostEqual(node["fontSize"], 16.8)

    def test_unrounded_autosize_width(self):
        atlas = Mock()
        atlas.advance.side_effect = lambda c, px: px / 2
        data = dict(
            m_text="1234",
            m_fontSize=20,
            m_enableAutoSizing=True,
            m_fontSizeMin=8,
            m_fontSizeMax=20,
            m_enableWordWrapping=False,
            _preview_style=dict(atlas=atlas, shaping=dict(monoAutoSize=True)),
        )
        for width, expected in [(40, 20), (39.9, 19.95)]:
            node = {}
            layout_text(data, 40, 24, 1, None, [], "", node, layout_width=width)
            self.assertAlmostEqual(node["fontSize"], expected)

    def test_paint_and_preferred_use_margins(self):
        data = dict(
            m_text="AB\nC",
            m_fontSize=20,
            m_margin=dict(x=2, y=3, z=4, w=5),
            m_HorizontalAlignment=4,
        )
        node = {}
        image = paint_text(data, (120, 60), 1, None, [], "", diagnostics=node)
        details = node["tmp"]
        self.assertTrue(details["inkBounds"])
        self.assertTrue(image.getbbox())
        self.assertEqual(len(details["lineMetrics"]), 2)
        for line in details["lineMetrics"]:
            self.assertAlmostEqual(line["x"] + line["advance"], 116, delta=0.002)
        box = fit_text(
            data,
            (0, 0, 120, 60),
            dict(x=0.5, y=0.5),
            dict(m_HorizontalFit=2, m_VerticalFit=2),
            1,
            None,
            [],
            "",
        )
        self.assertEqual(box[3], 52)
