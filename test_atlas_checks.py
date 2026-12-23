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

    def test_crops(self):
        from atlas_checks import evidence, Image
        from tempfile import TemporaryDirectory
        from pathlib import Path

        with TemporaryDirectory() as d:
            folder = Path(d)
            Image.new("RGB", (200, 200)).save(folder / "offline.png")
            items = [dict(rect=[-1, 0, 10, 10]), dict(rect=[201, 0, 5, 5])]
            evidence(folder, items)
            self.assertEqual(items[0]["cropBox"], (0, 0, 41, 42))
            self.assertTrue((folder / items[0]["crop"]).exists())
            self.assertNotIn("crop", items[1])
