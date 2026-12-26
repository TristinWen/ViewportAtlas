import json
import unittest
from offline_text import paint_text
from offline_text_probe import NAME_CASES, probe, compare_lines


class NameProbe(unittest.TestCase):
    def test_probe_private_names_and_right_align(self):
        result = probe(list(NAME_CASES.values()))
        self.assertEqual(len(result["rows"]), 8)
        self.assertNotIn(NAME_CASES["guild"], json.dumps(result, ensure_ascii=False))
        for sample in result["rows"]:
            for row in sample["lines"]:
                self.assertAlmostEqual(row["x"] + row["advance"], 192, delta=0.01)

    def test_native_ranges_include_removed_whitespace(self):
        node = {}
        paint_text(
            dict(m_fontSize=18, m_text="e\u0301\nAB"),
            (200, 80),
            1,
            None,
            [],
            "",
            diagnostics=node,
        )
        lines = node["tmp"]["lineMetrics"]
        self.assertEqual(lines[1]["firstCluster"], 2)
        refs = [[0, 2, lines[0]["baseline"]], [3, 4, lines[1]["baseline"] + 0.5]]
        delta = compare_lines(refs, node["tmp"])
        self.assertTrue(delta["complete"])
        self.assertTrue(all(row["sameRange"] for row in delta["pairs"]))
        self.assertEqual(delta["pairs"][1]["baselineError"], 0.5)
