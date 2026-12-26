import unittest
from offline_text import paint_text


class EffectEvidence(unittest.TestCase):
    def test_visual_changes_are_measured_without_reflow(self):
        node = {}
        data = dict(
            m_fontSize=24,
            m_text="Player",
            m_fontStyle=4,
            _preview_style=dict(effect_evidence=True, outline=((0, 255, 0, 255), 0.08)),
        )
        paint_text(data, (156, 48), 1, None, [], "Title", diagnostics=node)
        effects = node["tmp"]["effectDeltas"]
        self.assertEqual(set(effects), {"underline", "outline"})
        for entry in effects.values():
            self.assertGreater(entry["changedPixels"], 0)
            self.assertEqual(entry["lineDelta"], 0)
            self.assertEqual(entry["advanceDelta"], 0)
