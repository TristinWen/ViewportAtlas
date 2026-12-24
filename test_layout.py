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

    def test_preferred_height_with_static_children(self):
        from offline_layout import fit_group

        group = {
            "m_Script": {"guid": VERTICAL},
            "m_Padding": {"m_Top": 4, "m_Bottom": 3},
            "m_Spacing": 2.5,
            "m_ChildControlHeight": 0,
        }
        rows = [
            (index, {"m_SizeDelta": {"y": height}}, {})
            for index, height in enumerate([11, 13])
        ]
        self.assertEqual(
            fit_group(group, rows, (0, 5, 40, 0), {"y": 0}, {"m_VerticalFit": 2}, 1),
            [0, 5, 40, 33.5],
        )

    def test_grid_corner_and_padding(self):
        group = dict(
            m_CellSize=dict(x=20, y=10),
            m_Spacing=dict(x=3, y=4),
            m_StartCorner=1,
            m_Constraint=1,
            m_ConstraintCount=2,
        )
        slots = arrange(group, [(n, {}, {}) for n in range(3)], (0, 0, 60, 80), 1)
        self.assertEqual(slots[0], (23, 70, 20, 10))
        self.assertEqual(slots[2], (23, 56, 20, 10))

    def test_aspect_fit(self):
        from offline_layout import aspect_box

        self.assertEqual(
            aspect_box(
                dict(m_AspectMode=4, m_AspectRatio=2),
                (0, 0, 50, 25),
                (0, 0, 100, 100),
                dict(x=0.5, y=0.5),
            ),
            (-50, 0, 200, 100),
        )

    def test_natural_label_width(self):
        from offline_ui import preferred_text

        dims = preferred_text(
            {"m_text": "Hello", "m_fontSize": 20},
            {"m_SizeDelta": {"x": 0, "y": 24}},
            {},
            {"m_ChildControlWidth": 1},
            1,
            None,
            [],
            "Title",
        )
        self.assertGreater(dims["m_PreferredWidth"], 20)
        self.assertNotIn("m_PreferredHeight", dims)

    def test_wrap_preferred_height_at_explicit_width(self):
        from offline_ui import preferred_text

        element = preferred_text(
            dict(m_text="Long label " * 8, m_fontSize=20),
            dict(m_SizeDelta=dict(x=0, y=0)),
            dict(m_PreferredWidth=120),
            {},
            1,
            None,
            [],
            "label",
        )
        self.assertEqual(element["m_PreferredWidth"], 120)
        self.assertGreater(element["m_PreferredHeight"], 40)
