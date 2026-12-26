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

    def test_incremental(self):
        from atlas_checks import review, digest, save, Image
        from tempfile import TemporaryDirectory
        from pathlib import Path

        with TemporaryDirectory() as d:
            root = Path(d)
            folder = root / "one/20x20"
            folder.mkdir(parents=True)
            save(root / "suite.json", [dict(case="one", width=20, height=20)])
            Image.new("RGB", (20, 20)).save(folder / "offline.png")
            save(
                folder / "offline.json",
                dict(
                    nodes=[
                        dict(path="a", fileID="1", graphic="image", rect=[-4, 0, 8, 8])
                    ],
                    warnings=[],
                ),
            )
            save(
                folder / "offline.stamp",
                dict(
                    outputs=[
                        digest(folder / f"offline.{ext}") for ext in ("png", "json")
                    ]
                ),
            )
            self.assertTrue(review(root, {}, True)["baseline"])
            self.assertEqual(review(root, {}, True)["checked"], 0)
            self.assertEqual(review(root, {})["groups"], 1)
            crop = folder / "issue-0.png"
            crop.unlink()
            self.assertEqual(review(root, {}, True)["checked"], 1)
            result = review(root, dict(tolerance=5), True)
            self.assertEqual((result["resolved"], result["rebaseline"]), (0, 1))
            self.assertFalse(crop.exists())
            self.assertEqual(review(root, {}, True)["rebaseline"], 1)

    def test_masked_overflow_and_width_risk(self):
        node = dict(
            path="a",
            fileID="1",
            graphic="text",
            rect=[0, 0, 10, 10],
            masked=True,
            tmp=dict(overflowFlag=True, excess=[0, 5]),
        )
        frame = dict(nodes=[node], warnings=["a: approximate text exceeds rect"])
        self.assertEqual(
            [x["kind"] for x in detect(frame, 20, 20, {})], ["text-overflow"]
        )
        node.update(
            masked=False, tmp=dict(widthRisk=True, overflowFlag=False, excess=[8, 0])
        )
        self.assertEqual([x["kind"] for x in detect(frame, 20, 20, {})], ["text-width"])
