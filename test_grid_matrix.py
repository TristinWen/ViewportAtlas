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

