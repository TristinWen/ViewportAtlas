import unittest, tempfile
from pathlib import Path
from offline_ui import Preview, BUILTIN_UI
from test_offline import CARD


class BuiltinMask(unittest.TestCase):
    def test_hidden_mask(self):
        child = (
            CARD[CARD.index("---") :]
            .replace("&1", "&11")
            .replace("&2", "&12")
            .replace("&3", "&13")
            .replace("fileID: 1}", "fileID: 11}")
            .replace("m_Father: {fileID: 0}", "m_Father: {fileID: 2}")
            .replace("x: 10, y: 20", "x: 50, y: 50")
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Test.prefab"
            data = CARD.replace(
                "  m_Father:", "  m_Children: [{fileID: 12}]\n  m_Father:"
            )
            data += "  m_Sprite: {fileID: 10917, guid: " + BUILTIN_UI + "}\n"
            data += "--- !u!114 &4\nMonoBehaviour:\n  m_GameObject: {fileID: 1}\n  m_Script: {guid: mask}\n  m_ShowMaskGraphic: 0\n"
            path.write_text(data + child)
            im, warnings, _ = Preview(Path(tmp), path).draw(100, 60)
            self.assertEqual(im.getbbox(), (47, 17, 57, 37))
            self.assertTrue(any("viewport" in w for w in warnings))
