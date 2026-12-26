import tempfile
import unittest
from pathlib import Path

from offline_assets import AssetIndex, documents, IMAGE_SUFFIXES
from test_offline import CARD
from test_assets import INSTANCE


class Identifiers(unittest.TestCase):
    def test_missing_and_origin(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "Assets"
            folder.mkdir()
            idx = AssetIndex(root)
            guid = "b" * 32
            self.assertIsNone(idx.get(guid))
            self.assertTrue(
                any(
                    ".viewportatlas-unresolved-guid" in p.parts
                    for p in idx.dependencies
                )
            )
            for ext in IMAGE_SUFFIXES:
                f = folder / ("added" + ext)
                f.touch()
                f.with_name(f.name + ".meta").write_text("guid: " + guid)
                self.assertEqual(AssetIndex(root).get(guid), f.resolve())
                f.unlink()
            child = folder / "Child.prefab"
            child.write_text(CARD)
            child.with_name("Child.prefab.meta").write_text("guid: " + "a" * 32)
            host = folder / "Host.prefab"
            host.write_text(
                CARD + INSTANCE + INSTANCE.replace("99", "98").replace("&42", "&43")
            )
            docs = documents(host, AssetIndex(root), [])
            self.assertNotEqual(docs["99/1"][1]["_origin"], docs["98/1"][1]["_origin"])
            self.assertIn("a" * 32 + "#1", docs["99/1"][1]["_origin"])
