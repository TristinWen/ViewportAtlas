import tempfile
import unittest
from pathlib import Path
from offline_assets import AssetIndex, documents

BASE = """--- !u!114 &33
MonoBehaviour:
  m_Values: [{fileID: 0}]
  m_Count: 1
"""


def instance(index, source, fields):
    text = f"""--- !u!1001 &{index}
PrefabInstance:
  serializedVersion: 2
  m_SourcePrefab: {{fileID: 100100000, guid: {source * 32}}}
  m_Modification:
    serializedVersion: 3
    m_TransformParent: {{fileID: 0}}
    m_Modifications:
"""
    for prop, value in fields:
        text += f"""    - target: {{fileID: 33, guid: {"a" * 32}}}
      propertyPath: {prop}
      value: {value}
      objectReference: {{fileID: 2, guid: {"f" * 32}}}
"""
    return text


class Variants(unittest.TestCase):
    def test_base_variant_nested_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            assets = Path(tmp) / "Assets"
            assets.mkdir()
            for key, text in [
                ("a", BASE),
                (
                    "b",
                    instance(
                        12,
                        "a",
                        [
                            ("m_Values.Array.size", 3),
                            ("m_Values.Array.data[2]", ""),
                            ("m_Count", 3),
                        ],
                    ),
                ),
                (
                    "c",
                    instance(
                        13,
                        "b",
                        [
                            ("m_Values.Array.size", 2),
                            ("m_Values.Array.data[1]", ""),
                            ("m_Count", 4),
                        ],
                    ),
                ),
            ]:
                path = assets / (key + ".prefab")
                path.write_text(text)
                Path(str(path) + ".meta").write_text("guid: " + key * 32)
            warnings = []
            data = documents(path, AssetIndex(tmp), warnings)["13/12/33"][1]
            self.assertFalse(warnings)
            self.assertEqual(data["m_Values"][1]["guid"], "f" * 32)
            final = data["_overrides"]
            self.assertFalse(final["m_Values.Array.data[2]"]["effective"])
            self.assertEqual(final["m_Count"]["final"], 4)
            self.assertEqual(final["m_Count"]["instance"], "c" * 32 + "#13")
            self.assertEqual(len(data["_overrideHistory"]), 6)
