import unittest
from offline_layout import HORIZONTAL, VERTICAL, arrange


class GroupTests(unittest.TestCase):
    def test_flexible_width(self):
        group = dict(
            m_Script=dict(guid=HORIZONTAL), m_ChildForceExpandWidth=0, m_Spacing=10
        )
        rect = dict(m_SizeDelta=dict(x=0, y=0))
        children = [
            (1, rect, dict(m_PreferredWidth=30)),
            (2, rect, dict(m_FlexibleWidth=1)),
        ]
        self.assertEqual(
            arrange(group, children, (0, 0, 100, 30), 1),
            {1: [0, 0, 30, 30], 2: [40, 0, 60, 30]},
        )

    def test_top_down_padding(self):
        group = dict(
            m_Script=dict(guid=VERTICAL),
            m_ChildForceExpandHeight=0,
            m_Padding=dict(m_Top=5),
            m_Spacing=2,
        )
        children = [(i, dict(m_SizeDelta=dict(x=0, y=10)), {}) for i in range(2)]
        self.assertEqual(
            arrange(group, children, (0, 0, 60, 100), 2)[1], [0, 46, 60, 20]
        )
