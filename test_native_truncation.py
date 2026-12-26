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
