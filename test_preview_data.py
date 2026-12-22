import tempfile
import unittest
from pathlib import Path
from test_offline import CARD
from offline_ui import Preview

GROUP = """
--- !u!114 &4
MonoBehaviour:
  m_GameObject: {fileID: 1}
  m_Script: {guid: 59f8146938fff824cb5fd77236b75775}
  m_ChildForceExpandHeight: 0
  m_ChildControlHeight: 0
--- !u!114 &5
MonoBehaviour:
  m_GameObject: {fileID: 1}
  m_Script: {guid: 3312d7739989d2b4e91e6319e9a96d76}
"""


class MockTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.host = self.root / "Assets/Host.prefab"
        self.host.parent.mkdir()
        self.host.write_text(CARD + GROUP)
        (self.root / "Assets/Row.prefab").write_text(CARD.replace("Card", "Row"))
        self.preview = Preview(self.root, self.host)

    def test_clip_and_repeat(self):
        self.preview.configure(
            {
                "repeaters": [
                    {
                        "container": "Card",
                        "template": "Assets/Row.prefab",
                        "items": [{}, {}],
                    }
                ]
            }
        )
        im, _, nodes = self.preview.draw(100, 60)
        self.assertEqual(len(nodes), 3)
        self.assertEqual(nodes[2]["rect"], [47, 37, 10, 20])
        self.assertEqual(im.getbbox(), (47, 17, 57, 37))
        self.assertEqual(self.host.read_text(), CARD + GROUP)

    def test_reject_external_template(self):
        with self.assertRaises(ValueError):
            self.preview.configure(
                {
                    "repeaters": [
                        {
                            "container": "Card",
                            "template": "../outside.prefab",
                            "items": [{}],
                        }
                    ]
                }
            )

    def test_scale(self):
        _, _, nodes = self.preview.draw(200, 120, reference=(100, 60))
        self.assertEqual(nodes[0]["rect"], [94, 34, 20, 40])

    def test_relative_path(self):
        from test_compositing import PARENT, CHILD

        self.host.write_text(PARENT + CHILD)
        preview = Preview(self.root, self.host)
        self.assertEqual(preview.locate("Card/Icon"), 11)
        with self.assertRaises(ValueError):
            preview.locate("Card/Unknown")

    def test_scroll_to_top(self):
        from test_compositing import PARENT, CHILD

        self.host.write_text(
            PARENT
            + CHILD.replace("x: 10, y: 20", "x: 10, y: 60")
            + """
--- !u!114 &60
MonoBehaviour:
  m_GameObject: {fileID: 1}
  m_Script: {guid: example}
  m_Content: {fileID: 12}
  m_Viewport: {fileID: 2}
  m_Vertical: 1
"""
        )
        preview = Preview(self.root, self.host)
        preview.configure({"nodes": {"Card": {"scroll": [0, 1]}}})
        self.assertEqual(preview.draw(100, 60)[2][1]["rect"][1], 17)
