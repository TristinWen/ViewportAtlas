import unittest
from atlas_checks import detect


class Checks(unittest.TestCase):
    def test_hints(self):
        def node(path, x, **kw):
            return dict(
                path=path, rect=[x, 0, 10, 10], fileID=path, graphic="text", **kw
            )

        frame = dict(
            nodes=[
                node("a", -3),
                node("b", 1),
                node("c", 23, masked=True),
                node("d", 22, hidden=True),
                node("e", 21),
            ],
            warnings=["a: approximate text exceeds rect"],
        )
        self.assertEqual(
            [i["kind"] for i in detect(frame, 20, 20, {})],
            ["bounds", "text-overflow", "text-overlap", "offscreen"],
        )
        self.assertEqual(detect(frame, 20, 20, dict(ignore=["a", "e"])), [])
