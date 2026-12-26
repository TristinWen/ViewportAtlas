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

    def test_geometry_without_any_rasterization(self):
        from unittest.mock import patch

        yaml = (
            PARENT
            + CHILD
            + """--- !u!114 &60
MonoBehaviour:
  m_GameObject: {fileID: 1}
  m_Script: {guid: 3312d7739989d2b4e91e6319e9a96d76}
  m_Softness: {x: 2, y: 4}
"""
        )
        rendered = self.draw(yaml, trace=True)[1]
        with patch("PIL.Image.new", side_effect=AssertionError):
            image, nodes, _ = self.draw(yaml, geometry_only=True, trace=True)
        self.assertIsNone(image)
        self.assertEqual(nodes[0].pop("pixelChecks"), "pending")
        for a, b in zip(rendered, nodes):
            for field in ("rect", "visibleRect", "trace", "drawn"):
                self.assertEqual(a[field], b[field])
        self.assertEqual(nodes[1]["clip"], [47, 17, 57, 37])

    def test_unrounded_mirrored_pivot(self):
        yaml = PARENT.replace("x: 2, y: 3", "x: 2.25, y: 3") + CHILD.replace(
            "  m_Father:", "  m_LocalScale: {x: -1, y: 1}\n  m_Father:"
        )
        _, nodes, _ = self.draw(yaml, trace=True, geometry_only=True)
        trace = nodes[1]["trace"]
        self.assertEqual(trace["worldCorners"][0], (57.25, 17.0))
        self.assertEqual(trace["worldCorners"][1], (47.25, 17.0))

    def test_disabled_canvas_keeps_layout_but_never_draws(self):
        yaml = (
            PARENT
            + CHILD
            + """--- !u!223 &60
Canvas:
  m_GameObject: {fileID: 11}
  m_Enabled: 0
  m_OverrideSorting: 1
  m_SortingOrder: -1
"""
        )
        image, nodes, _ = self.draw(yaml)
        self.assertEqual(image.getpixel((52, 25)), (255, 0, 0, 255))
        self.assertTrue(nodes[1]["hidden"])
        self.assertFalse(nodes[1]["canvasEnabled"])
        self.assertGreater(nodes[0]["drawOrder"], nodes[1]["drawOrder"])

    def test_unresolved_image_uses_clipped_area(self):
        yaml = (
            PARENT
            + CHILD
            + "  m_Sprite: {fileID: 21300000, guid: abcdefabcdefabcdefabcdefabcdefab}\n"
        )
        _, nodes, _ = self.draw(yaml)
        self.assertEqual(nodes[1]["unknownTextureArea"], 200)
