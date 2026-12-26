import unittest
from offline_text import fit_text, paint_text
from offline_measure import preferred_text


class LineBoxes(unittest.TestCase):
    def test_fit_and_draw_agree_on_mixed_sizes(self):
        data = dict(
            m_fontSize=16,
            m_text="<size=30>A</size>b\n<size=10>C</size>",
            m_margin=dict(y=1, w=2),
        )
        fitted = fit_text(
            data,
            (0, 0, 100, 10),
            dict(y=1),
            dict(m_VerticalFit=2),
            1,
            None,
            [],
            "Label",
        )
        self.assertAlmostEqual(fitted[3], 49)
        preferred = preferred_text(
            data, dict(m_SizeDelta=dict(x=0, y=0)), {}, {}, 1, None, [], "Label", 100
        )
        self.assertAlmostEqual(preferred["m_PreferredHeight"], 49)
        node = {}
        paint_text(data, (100, 49), 1, None, [], "Label", diagnostics=node)
        lines = node["tmp"]["lineMetrics"]
        self.assertAlmostEqual(lines[0]["baseline"], 25)
        self.assertAlmostEqual(lines[1]["baseline"], 45)
        self.assertTrue(all(line["inkBounds"] for line in lines))
        self.assertFalse(node["tmp"]["overflow"])
        paint_text(
            dict(data, m_overflowMode=3),
            (100, 44),
            1,
            None,
            [],
            "Label",
            diagnostics=node,
        )
        self.assertEqual(node["tmp"]["visibleLines"], 1)
