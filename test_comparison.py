import unittest
from PIL import Image
from compare_ui import CLEAR, delta_stats, layout_stats
from comparison_capture import mock_code


class ComparisonTests(unittest.TestCase):
    def test_background_not_counted(self):
        native = Image.new("RGB", (100, 60), CLEAR)
        im = native.copy()
        native.putpixel((12, 15), (60, 70, 80))
        im.putpixel((12, 15), (90, 70, 80))
        _, result = delta_stats(native, im)
        self.assertEqual(result["mae"], 10)
        self.assertEqual(result["within10"], 0)
        with self.assertRaises(ValueError):
            delta_stats(native, im.resize((2, 2)))

    def test_origin_and_matching(self):
        stats = layout_stats(
            {"boxes": [["a", 1, 2, 4, 6], ["b", 1, 2, 4, 6]]},
            [{"path": "Parent/a", "rect": [1, 4, 3, 4]}],
            10,
        )
        self.assertEqual(
            (stats["matched"], stats["total"], stats["maxEdge"]), (1, 2, 0)
        )

    def test_mock_escapes_quotes(self):
        code = mock_code({"nodes": {"Title": {"text": 'Say "hi"'}}})
        self.assertIn('Say \\"hi\\"', code)

    def test_union_includes_missing_and_extra_pixels(self):
        left = Image.new("RGB", (30, 40), CLEAR)
        right = left.copy()
        left.putpixel((1, 15), (0, 0, 0))
        right.putpixel((24, 3), (255, 255, 255))
        _, stats = delta_stats(left, right)
        self.assertEqual(stats["bounds"], (1, 3, 25, 16))
        _, stats = delta_stats(left, left)
        self.assertEqual(stats["bounds"], (1, 15, 2, 16))
        self.assertEqual(stats["within10"], 100)


class MeshTests(unittest.TestCase):
    def test_only_link_verified_submeshes(self):
        boxes = [
            [p, 0, 0, 5, 5] for p in ("label", "label/mesh", "label/TMP SubMeshUI")
        ]
        nodes = [dict(path="Root/label", rect=[0, 5, 5, 5], graphic="text")]
        stats = layout_stats(dict(boxes=boxes, tmp=[[1]]), nodes, 10)
        self.assertEqual(
            (stats["directMatched"], stats["matched"], stats["total"]), (1, 2, 3)
        )
        self.assertEqual(stats["unmatched"], ["label/TMP SubMeshUI"])
        self.assertEqual(
            layout_stats(dict(boxes=boxes, tmp=[[1]]), nodes * 2, 10)["matched"], 0
        )

    def test_tmp_flag_scoring(self):
        boxes = [[p, 0, 0, 5, 5] for p in ("a", "b", "c", "d")]
        nodes = [
            dict(
                path="Root/" + p,
                rect=[0, 5, 5, 5],
                tmp=dict(lines=1, overflowFlag=p in "ac"),
            )
            for p in "abcd"
        ]
        stats = layout_stats(
            dict(boxes=boxes, tmp=[[i, 1, i < 2, False] for i in range(4)]), nodes, 10
        )
        self.assertEqual([stats["tmp"][k] for k in ("tp", "fp", "tn", "fn")], [1] * 4)
        self.assertEqual(len(stats["tmpDifferences"]), 2)

    def test_ambiguous_siblings_and_character_evidence(self):
        sample = dict(
            boxes=[["Label", 1, 0, 2, 1], ["Label", 0, 0, 1, 1]],
            sourceIds=["b#2", "a#1"],
            tmp=[[0, 1, False, False, 15, [[0, 3, 7]]]],
        )
        nodes = [
            dict(
                path="Root/Label",
                sourceId=s,
                rect=[i, 0, 1, 1],
                tmp=dict(
                    lines=1,
                    fontSize=15,
                    overflowFlag=False,
                    lineMetrics=[dict(baseline=6, firstCluster=0, lastCluster=3)],
                ),
            )
            for i, s in enumerate(["a#1", "b#2"])
        ]
        result = layout_stats(sample, nodes, 1)
        self.assertEqual((result["directMatched"], result["maxEdge"]), (2, 0))
        self.assertEqual(result["lineDetails"][0]["baselineErrors"], [1])
        self.assertEqual(
            layout_stats(dict(sample, sourceIds=[]), nodes, 1)["directMatched"], 0
        )
