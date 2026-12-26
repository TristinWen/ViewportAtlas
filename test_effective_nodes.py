from pathlib import Path
import tempfile
import unittest

from atlas_checks import detect
from offline_ui import Preview
from test_compositing import PARENT, CHILD


class EffectiveNodesTests(unittest.TestCase):
    def draw(self, yaml, data=None, **options):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "Assets/Card.prefab"
            path.parent.mkdir()
            path.write_text(yaml)
            preview = Preview(root, path)
            preview.configure(data or {})
            image, warnings, nodes = preview.draw(100, 60, **options)
            issues = detect(dict(warnings=warnings, nodes=nodes), 100, 60, {})
            return image, nodes, issues

    def test_scrolling_only_suppresses_the_configured_axis(self):
        scroll = """--- !u!114 &60
MonoBehaviour:
  m_GameObject: {fileID: 1}
  m_Script: {guid: example}
  m_Content: {fileID: 12}
  m_Viewport: {fileID: 2}
  m_Vertical: 1
  m_Horizontal: 0
"""
        data = {"nodes": {"Card": {"scroll": [0, 1]}}}
        for width in (10, 120):
            yaml = (
                PARENT + CHILD.replace("x: 10, y: 20", f"x: {width}, y: 100") + scroll
            )
            _, nodes, issues = self.draw(yaml, data)
            self.assertEqual(nodes[1]["scrollAxes"], (False, True))
            self.assertEqual(any(i["kind"] == "bounds" for i in issues), width > 10)

    def test_hidden_toggle_and_placeholder_still_participate_in_layout(self):
        for fields in (
            "m_IsOn: 0\n  graphic: {fileID: 13}",
            "m_TextComponent: {fileID: 0}\n  m_Text: ok\n  m_Placeholder: {fileID: 13}",
        ):
            control = (
                """--- !u!114 &60
MonoBehaviour:
  m_GameObject: {fileID: 1}
  m_TargetGraphic: {fileID: 3}
  m_Script: {guid: example}
  """
                + fields
                + "\n"
            )
            image, nodes, issues = self.draw(
                PARENT + CHILD.replace("x: 10, y: 20", "x: 140, y: 20") + control
            )
            self.assertTrue(nodes[1]["hidden"])
            self.assertTrue(nodes[1]["layoutParticipant"])
            self.assertFalse(nodes[1]["drawn"])
            self.assertFalse(nodes[1]["interactive"])
            self.assertFalse(issues)
            self.assertEqual(image.getbbox(), (47, 17, 57, 37))
