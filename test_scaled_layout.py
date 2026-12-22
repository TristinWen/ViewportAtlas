import unittest
from offline_layout import arrange, fit_group, HORIZONTAL


class ScaleTests(unittest.TestCase):
    def test_scaled_pivot_and_fitter(self):
        g = dict(
            m_Script=dict(guid=HORIZONTAL),
            m_ChildScaleWidth=1,
            m_ChildControlWidth=0,
            m_ChildForceExpandWidth=0,
        )
        r = dict(
            m_SizeDelta=dict(x=100, y=20), m_LocalScale=dict(x=0.5), m_Pivot=dict(x=0.5)
        )
        children = [(1, r, {}), (2, r, {})]
        box = fit_group(
            g, children, [0, 0, 300, 20], dict(x=0), dict(m_HorizontalFit=2), 1
        )
        self.assertEqual(box[2], 100)
        a = arrange(g, children, box, 1)
        self.assertEqual(a[1], [-25, 0, 100, 20])
        self.assertEqual(a[2][0], 25)
        g["m_ChildScaleWidth"] = 0
        self.assertEqual(arrange(g, children, box, 1)[2][0], 100)
