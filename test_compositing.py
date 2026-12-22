from pathlib import Path
import tempfile
import unittest
from PIL import Image
from offline_ui import Preview
from test_offline import CARD

CHILD = (
    CARD[CARD.index("--- !u!1 ") :]
    .replace("&1\n", "&11\n")
    .replace("&2\n", "&12\n")
    .replace("&3\n", "&13\n")
    .replace("fileID: 1}", "fileID: 11}")
    .replace("m_Father: {fileID: 0}", "m_Father: {fileID: 2}")
    .replace("m_Name: Card", "m_Name: Icon")
    .replace("x: 2, y: 3", "x: 0, y: 0")
    .replace("r: 1, g: 0", "r: 0, g: 1")
)
PARENT = CARD.replace("  m_Father:", "  m_Children: [{fileID: 12}]\n  m_Father:")
MASK = """--- !u!114 &5
MonoBehaviour:
  m_GameObject: {fileID: 1}
  m_Script: {guid: example}
  m_ShowMaskGraphic: 0
"""


class CompositingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.host = self.root / "Assets/Card.prefab"
        self.host.parent.mkdir()
        im = Image.new("RGBA", (10, 20), "white")
        im.paste((0, 0, 0, 0), (0, 0, 5, 20))
        im.save(self.host.with_suffix(".png"))
        self.guid = "d" * 32
        self.host.with_suffix(".png.meta").write_text("guid: " + self.guid)

    def preview(self, text):
        self.host.write_text(text)
        return Preview(self.root, self.host)

    def masked(self, child):
        return self.preview(
            PARENT
            + "  m_Sprite: {fileID: 21300000, guid: "
            + self.guid
            + "}\n"
            + MASK
            + child
        ).draw(100, 60)[0]

    def test_hidden_mask_clips_child_without_painting(self):
        im = self.masked(CHILD + "  m_Color: {r: 0, g: 1, b: 0, a: 0.5}\n")
        self.assertEqual(im.getbbox(), (52, 17, 57, 37))
        self.assertEqual(im.getpixel((54, 20)), (0, 255, 0, 128))

    def test_maskable_false(self):
        self.assertEqual(
            self.masked(CHILD + "  m_Maskable: 0\n").getbbox(), (47, 17, 57, 37)
        )
