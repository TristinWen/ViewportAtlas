import unittest
from types import SimpleNamespace
from offline_measure import GroupMeasure


class FitHeightErrors(unittest.TestCase):
    def test_chain(self):
        a = dict(m_GameObject=dict(fileID=10), m_Father=dict(fileID=2))
        b = dict(m_GameObject=dict(fileID=11))
        frame = SimpleNamespace(
            fit_height=(10, 0, None),
            root={},
            rects={1: a, 2: b},
            objects={10: dict(m_Name="Row"), 11: dict(m_Name="Parent")},
        )
        measure = GroupMeasure(1, {}, [])
        with self.assertRaisesRegex(ValueError, "Missing.*List.*Row -> Parent"):
            measure.fit_height(frame, "List", 80)
        b["m_Father"] = dict(fileID=1)
        with self.assertRaisesRegex(ValueError, "Cyclic.*List.*Row -> Parent -> Row"):
            measure.fit_height(frame, "List", 80)
