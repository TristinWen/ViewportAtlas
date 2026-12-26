import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from offline_assets import AssetIndex
from offline_glyphs import break_strength
from offline_text import layout_text
from project_rules import ProjectRules, save


class ProjectFonts(unittest.TestCase):
    def test_default_project_and_line_tables(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, VIEWPORTATLAS_HOME=tmp),
        ):
            root = Path(tmp) / "App"
            folder = root / "Assets/Resources"
            folder.mkdir(parents=True)
            (folder / "TMP Settings.asset").write_text("""--- !u!114 &1
MonoBehaviour:
  m_defaultFontAsset: {fileID: 12, guid: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa}
  m_leadingCharacters: {fileID: 13, guid: bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb}
  m_followingCharacters: {fileID: 14, guid: cccccccccccccccccccccccccccccccc}
""")
            for letter, name, value in [
                (
                    "a",
                    "Dynamic.asset",
                    "m_SourceFontFileGUID: " + "d" * 32 + "\nm_AtlasPopulationMode: 1",
                ),
                ("b", "Lead.txt", "$"),
                ("c", "Follow.txt", "%"),
                ("d", "Missing.ttf", "unavailable"),
            ]:
                (folder / name).write_text(value)
                (folder / (name + ".meta")).write_text("guid: " + letter * 32)
            idx = AssetIndex(root)
            style = idx.text_style({})
            self.assertFalse(break_strength("$", "1", style["breaks"]))
            self.assertFalse(break_strength("1", "%", style["breaks"]))
            self.assertEqual(style["origin"], "dynamic-source")
            node = {}
            layout_text(
                dict(m_text="123", _preview_style=style), 200, 60, 1, None, [], "", node
            )
            self.assertEqual(node["tmp"]["fonts"][0]["origin"], "system-fallback")
            self.assertEqual(node["tmp"]["fontModel"], "approximation")
            idx.dependencies.clear()
            idx.text_style({})
            self.assertIn((folder / "Follow.txt").resolve(), idx.dependencies)
            save(
                ProjectRules(root).home / "assets.local.json",
                {
                    "lineBreaks": {"noEnd": "<", "breakAfter": "_"},
                    "fonts": [{"file": "Resources/Missing.ttf", "index": 1}],
                },
            )
            style = AssetIndex(root).text_style({})
            self.assertEqual(style["fallbacks"][-1]["faceIndex"], 1)
            self.assertEqual(break_strength("_", "3", style["breaks"]), 2)
            self.assertEqual(style["breaks"]["noEnd"], "<")
