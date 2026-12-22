import tempfile
import unittest
from pathlib import Path

from offline_ui import Preview
from test_offline import CARD

INSTANCE = """
--- !u!1001 &99
PrefabInstance:
  m_SourcePrefab: {fileID: 100100000, guid: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa}
  m_Modification:
    m_TransformParent: {fileID: 2}
    m_Modifications:
    - target: {fileID: 1}
      propertyPath: m_Name
      value: Nested
    - target: {fileID: 2}
      propertyPath: m_SizeDelta.x
      value: 5.5
--- !u!224 &42 stripped
RectTransform:
  m_PrefabInstance: {fileID: 99}
  m_CorrespondingSourceObject: {fileID: 2}
"""


class AssetTests(unittest.TestCase):
    def test_instance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assets = root / "Assets"
            assets.mkdir()
            child = assets / "Child.prefab"
            child.write_text(CARD)
            (assets / "Child.prefab.meta").write_text("guid: " + "a" * 32)
            host = assets / "Parent.prefab"
            host.write_text(
                CARD.replace("  m_Father:", "  m_Children: [{fileID: 42}]\n  m_Father:")
                + INSTANCE
            )
            p = Preview(root, host)
            _, warnings, nodes = p.draw(120, 120)
            self.assertEqual(nodes[1]["path"], "Card/Nested")
            self.assertEqual(p.rects[42]["m_SizeDelta"]["x"], 5.5)
            self.assertFalse(warnings)
            child.write_text(INSTANCE)
            with self.assertRaisesRegex(ValueError, "Cyclic"):
                Preview(root, host)
