import itertools
import unittest

from offline_layout import arrange, fit_group


class GridMatrixTests(unittest.TestCase):
    def test_fit_then_place(self):
        for corner, axis, constraint, n in itertools.product(
            range(4), range(2), range(3), (0, 1, 9, 10)
        ):
            with self.subTest(corner=corner, axis=axis, constraint=constraint, n=n):
                group = dict(
                    m_CellSize=dict(x=20, y=10),
                    m_Spacing=dict(x=3, y=2),
                    m_Padding=dict(m_Left=1, m_Right=2, m_Top=3, m_Bottom=4),
                    m_StartCorner=corner,
                    m_StartAxis=axis,
                    m_Constraint=constraint,
                    m_ConstraintCount=3,
                )
                entries = [(i, {}, {}) for i in range(n)]
                box = fit_group(
                    group,
                    entries,
                    (0, 0, 0, 0),
                    dict(x=0, y=0),
                    dict(m_HorizontalFit=2, m_VerticalFit=2),
                    1,
                )
                slots = arrange(group, entries, box, 1)
                self.assertEqual(len(set(slots.values())), n)
                if n == 9:
                    self.assertEqual(box[2:], [69, 41])
                for x, y, width, height in slots.values():
                    self.assertGreaterEqual(x, 1)
                    self.assertGreaterEqual(y, 4)
                    self.assertLessEqual(x + width, box[2] - 2)
                    self.assertLessEqual(y + height, box[3] - 3)
                if n > 1:
                    x0, y0 = slots[0][:2]
                    self.assertEqual(x0 == 1, not corner & 1)
                    self.assertEqual(y0 == box[3] - 13, not corner & 2)
                    self.assertEqual(slots[1][0] == x0, bool(axis))

    def test_layout_priorities_and_room_matrix(self):
        from offline_layout import merge_element, HORIZONTAL

        def resolve(pref, priority, minimum=-1):
            return dict(
                m_LayoutPriority=priority,
                m_PreferredWidth=pref,
                m_MinWidth=minimum,
                m_FlexibleWidth=-1,
            )

        first = merge_element({}, resolve(42, 1, 20))
        for component in (resolve(32, 3), resolve(36, 3), resolve(24, 1)):
            first = merge_element(first, component)
        self.assertEqual(first["m_PreferredWidth"], 36)
        self.assertEqual(first["m_MinWidth"], 20)
        group = dict(m_Script=dict(guid=HORIZONTAL), m_ChildForceExpandWidth=0)
        rect = dict(m_SizeDelta=dict(x=0, y=0))
        children = [(0, rect, first), (1, rect, dict(first, m_FlexibleWidth=2))]
        for width, expected in [
            (30, (20, 20)),
            (52, (26, 26)),
            (72, (36, 36)),
            (100, (36, 64)),
        ]:
            trace = {}
            slots = arrange(group, children, (0, 0, width, 10), 1, trace)
            self.assertEqual(tuple(v[2] for v in slots.values()), expected)
            self.assertEqual(trace[0]["width"]["source"], "LayoutElement")
            self.assertEqual(trace[1]["width"]["allocated"], expected[1])
