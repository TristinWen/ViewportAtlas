import unittest, tempfile
from pathlib import Path
from offline_ui import Preview
from test_offline import CARD


class OverrideTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        p = root / "Card.prefab"
        p.write_text(CARD)
        self.v = Preview(root, p)

    def test_order_and_isolation(self):
        self.v.configure(
            dict(
                overrides=[
                    dict(path="Card", anchoredPosition=[0, 0]),
                    dict(
                        path="Card", when=dict(orientation="landscape"), scale=[2, 1, 1]
                    ),
                    dict(
                        path="Card", when=dict(width=100, height=60), sizeDelta=[12, 10]
                    ),
                ]
            )
        )
        for w, h, expected in [
            (100, 60, [38, 25, 24, 10]),
            (60, 100, [25, 40, 10, 20]),
            (100, 60, [38, 25, 24, 10]),
        ]:
            im, _, nodes = self.v.draw(w, h)
            self.assertEqual(nodes[0]["rect"], expected)
        self.assertNotIn("m_LocalScale", self.v.root)

    def test_reject_invalid(self):
        for patch in [
            dict(scale=[1, 2]),
            dict(pivot=[True, 0]),
            dict(anchorMin=[0, float("nan")]),
            dict(typo=[0, 0]),
            dict(when=dict(width=-1)),
            dict(path="missing", sizeDelta=[0, 0]),
        ]:
            with self.assertRaises(ValueError):
                self.v.configure({"overrides": [{"path": "Card", **patch}]})
