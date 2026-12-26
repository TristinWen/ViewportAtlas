from unittest import TestCase
from atlas_focus import select_frames


class TestEvidence(TestCase):
    def test_high_risk_beats_multiple_low_risks(self):
        rows = [
            dict(
                groupId="r", case="popup", priority="high", sizes=["160x90", "100x100"]
            ),
            dict(groupId="1", case="card", priority="review", sizes=["50x60"]),
            dict(groupId="2", case="card", priority="review", sizes=["50x60"]),
        ]
        got = select_frames(rows, {"r", "1", "2"}, 1, 15000)
        self.assertEqual(
            got["evidence"], [dict(path="popup/100x100/offline.png", groups=1)]
        )
        self.assertEqual(got["unrepresented"], 2)
        self.assertEqual(
            select_frames(rows, {"r", "1", "2"}, 2, 13000)["unrepresented"], 0
        )
        self.assertEqual(
            select_frames(rows, {"r", "1", "2"}, 2, 12999)["unrepresented"], 2
        )
        self.assertEqual(select_frames(rows, {"r"}, 0, 20000)["pixels"], 0)
        self.assertEqual(select_frames(rows, {"1"}, 3, 12000)["pixels"], 3000)
