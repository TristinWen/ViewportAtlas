import unittest
from offline_text import paint_text


class Truncation(unittest.TestCase):
    def test_empty_and_truncation_are_not_overflowing(self):
        for mode in (1, 3):
            for text in ("", "LongName" * 12, "A\nB\nC"):
                node = {}
                paint_text(
                    dict(
                        m_text=text,
                        m_fontSize=20,
                        m_overflowMode=mode,
                        m_enableWordWrapping=0,
                    ),
                    (75, 22),
                    1,
                    None,
                    [],
                    "",
                    diagnostics=node,
                )
                result = node["tmp"]
                self.assertEqual(result["lines"], int(bool(text)))
                self.assertFalse(result["overflowFlag"])
                self.assertEqual(result["truncated"], bool(text))
                self.assertEqual(result["overflow"], bool(text))
                self.assertEqual(result["firstLostCluster"] is not None, bool(text))
                self.assertEqual(len(result["lineMetrics"]), int(bool(text)))

    def test_line_coordinates_and_terminator(self):
        data = dict(
            m_text="ABCDEFGHIJ",
            m_fontSize=20,
            m_enableWordWrapping=False,
            m_overflowMode=3,
            m_VerticalAlignment=512,
        )
        for height in (38, 40):
            node = {}
            paint_text(
                data, (42, height), 1, None, [], "", diagnostics=node, layout_height=39
            )
            row = node["tmp"]["lineMetrics"][0]
            self.assertAlmostEqual(row["baseline"], 25.5)
            self.assertEqual(row["lastCharacter"], row["lastSourceCharacter"] + 1)
            self.assertTrue(row["terminalMarker"])
