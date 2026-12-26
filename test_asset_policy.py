import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from offline_assets import AssetIndex
from project_rules import ProjectRules, save


class PolicyTests(unittest.TestCase):
    def test_explicit_roots_and_alias_priority(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, VIEWPORTATLAS_HOME=tmp),
        ):
            root = Path(tmp).resolve() / "App"
            assets = root / "Assets"
            assets.mkdir(parents=True)
            ext = root.parent / "external"
            ext.mkdir()
            (ext / "Brand.png").touch()
            (ext / "Brand.png.meta").write_text("guid: " + "a" * 32)
            (assets / "Default.png").touch()
            outside = ext.parent / "restricted.png"
            outside.touch()
            self.assertIsNone(AssetIndex(root).get("a" * 32))
            config = ProjectRules(root).home / "assets.local.json"
            save(
                config,
                dict(
                    roots=[str(ext)],
                    locale="es-ES",
                    state="on",
                    aliases={
                        "banner": {"default": "Default.png", "es": "Brand.png"},
                        "unsafe": str(outside),
                        "bad": "../restricted.png",
                    },
                ),
            )
            idx = AssetIndex(root)
            idx.start_index()
            self.assertEqual(idx.get("a" * 32), ext / "Brand.png")
            self.assertEqual(idx.get("banner"), ext / "Brand.png")
            self.assertTrue(
                any(
                    ".viewportatlas-unresolved-guid" in p.parts
                    for p in idx.dependencies
                )
            )
            self.assertIsNone(idx.get("unsafe"))
            self.assertIsNone(idx.get("bad"))
            idx.flush_index()
            self.assertNotIn("a" * 32, idx.ledger)
            (assets / "P.png").touch()
            (assets / "P.png.meta").write_text("guid: " + "a" * 32)
            idx = AssetIndex(root)
            self.assertEqual(idx.get("a" * 32), assets / "P.png")
            self.assertIsNone(idx.get("f" * 32))
            self.assertTrue(any("Duplicate" in x for x in idx.warnings))

    def test_cached_dependencies(self):
        with tempfile.TemporaryDirectory() as tmp:
            idx = AssetIndex(tmp)
            idx.text_style(dict(m_fontAsset=dict(guid="b" * 32)))
            expected = idx.dependencies
            idx.dependencies = set()
            idx.text_style(dict(m_fontAsset=dict(guid="b" * 32)))
            self.assertTrue(expected)
            self.assertEqual(expected, idx.dependencies)

    def test_unsafe_ledger_and_host(self):
        from offline_assets import documents

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "App"
            (root / "Assets").mkdir(parents=True)
            index = AssetIndex(root)
            index.ledger = {"b" * 32: "Assets/../../private.bin"}
            self.assertIsNone(index.get("b" * 32))
            with self.assertRaisesRegex(ValueError, "outside"):
                documents(root.parent / "Private.prefab", index, [])
