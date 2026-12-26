from pathlib import Path
import tempfile
import unittest

from offline_assets import AssetIndex, apply_override, documents
from test_assets import INSTANCE
from test_offline import CARD

ADDED = """
--- !u!1 &44
GameObject:
  m_Name: Added
--- !u!224 &45
RectTransform:
  m_GameObject: {fileID: 44}
  m_Father: {fileID: 42}
--- !u!114 &46
MonoBehaviour:
  m_PreferredWidth: 55
  m_IgnoreLayout: 0
--- !u!114 &47
MonoBehaviour:
  m_Color: {r: 1, g: 0, b: 0, a: 1}
  m_Sprite: {fileID: 0}
"""
CHANGES = """    m_AddedGameObjects:
    - targetCorrespondingSourceObject: {fileID: 2}
      insertIndex: 0
      addedObject: {fileID: 45}
    m_AddedComponents:
    - targetCorrespondingSourceObject: {fileID: 1}
      addedObject: {fileID: 46}
    - targetCorrespondingSourceObject: {fileID: 1}
      addedObject: {fileID: 47}
"""


class ExpansionTests(unittest.TestCase):
    def test_instance_additions(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "Assets"
            folder.mkdir()
            (folder / "Child.prefab").write_text(CARD)
            (folder / "Child.prefab.meta").write_text("guid: " + "a" * 32)
            host = folder / "Parent.prefab"
            host.write_text(
                CARD
                + INSTANCE.replace(
                    "    m_Modifications:", CHANGES + "    m_Modifications:"
                )
                + ADDED
            )
            warnings = []
            result = documents(host, AssetIndex(tmp), warnings)
            self.assertFalse(warnings)
            self.assertEqual(result[42][1]["m_Children"], [dict(fileID=45)])
            self.assertEqual(result[45][1]["m_Father"]["fileID"], 42)
            for key in (46, 47):
                self.assertEqual(result[key][1]["m_GameObject"]["fileID"], "99/1")
            self.assertEqual(
                result["99/1"][1]["_overrides"]["m_Name"]["value"], "Nested"
            )

    def test_arrays_and_malformed(self):
        data = {"m_Values": [{"fileID": 1}]}

        def patch(size):
            return apply_override(
                data, dict(propertyPath="m_Values.Array.size", value=str(size))
            )

        self.assertTrue(patch(2))
        self.assertTrue(
            apply_override(
                data,
                dict(
                    propertyPath="m_Values.Array.data[1]",
                    objectReference=dict(fileID=93),
                ),
            )
        )
        self.assertEqual([v["fileID"] for v in data["m_Values"]], [1, 93])
        self.assertFalse(patch(100000))
        self.assertTrue(patch(0))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Bad.prefab"
            for content, reason in [
                (b"", "empty"),
                (b"\x00", "binary"),
                (b"version https://git-lfs.github.com/spec/v1", "Git LFS"),
                (b"not Unity", "headers"),
                (b"--- !u!1 &1\nExtra: [", "malformed"),
            ]:
                path.write_bytes(content)
                with self.assertRaisesRegex(ValueError, reason):
                    documents(path, AssetIndex(tmp), [])
