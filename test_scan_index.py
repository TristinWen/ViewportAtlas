from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

from atlas_setup import scan_inventory
from project_rules import load


class DiscoveryTests(unittest.TestCase):
    def test_incremental_classification_metadata_changes_and_filter(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            assets = root / "Assets"
            assets.mkdir()
            out = root / "results"
            child = assets / "Child.prefab"
            child.write_text("RectTransform:\nm_Text: A")
            meta = assets / "Child.prefab.meta"
            meta.write_text("guid: " + "a" * 32)
            host = assets / "Host.prefab"
            host.write_text("PrefabInstance:\nm_SourcePrefab: {guid: " + "a" * 32 + "}")
            first = scan_inventory(root, out, "child")
            self.assertEqual(first["excluded"], 1)
            self.assertEqual(
                load(out / "inventory.json", {})["Assets/Child.prefab"]["reason"],
                "mounted",
            )
            with patch("atlas_setup.classify", side_effect=AssertionError):
                warm = scan_inventory(root, out)
                self.assertEqual((warm["reused"], warm["metadataRead"]), (2, 0))
                meta.write_text("guid: " + "b" * 32 + "\n")
                changed = scan_inventory(root, out, limit=1)
                self.assertEqual(
                    (changed["metadataRead"], changed["truncated"]), (1, 1)
                )
            host.unlink()
            changed = scan_inventory(root, out)
            self.assertEqual((changed["removed"], changed["classified"]), (1, 0))
            self.assertEqual(scan_inventory(root, out, full=True)["classified"], 1)
