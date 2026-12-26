import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from offline_assets import AssetIndex
from offline_glyphs import break_strength, clusters
from offline_text import layout_text, measure_lines
from test_atlas_pages import FONT


class Glyphs(unittest.TestCase):
    def test_chain_with_cycle_and_static_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "Assets"
            folder.mkdir()
            for key, other in [("a", "b"), ("b", "a")]:
                path = folder / (key + ".asset")
                data = (
                    "  m_FallbackFontAssetTable:\n  - {fileID: 2, guid: "
                    + other * 32
                    + "}\n"
                )
                body = FONT if key == "b" else "--- !u!114 &3\nMonoBehaviour:\n"
                path.write_text(
                    body.replace("MonoBehaviour:\n", "MonoBehaviour:\n" + data)
                )
                path.with_suffix(".asset.meta").write_text("guid: " + key * 32)
            style = AssetIndex(tmp).text_style({"m_fontAsset": {"guid": "a" * 32}})
            self.assertEqual(len(style["fallbacks"]), 1)
            node = {}
            result = layout_text(
                dict(m_text="AA", m_fontSize=12, _preview_style=style),
                200,
                50,
                1,
                None,
                [],
                "",
                node,
            )
            self.assertEqual(result[3], [14])
            self.assertEqual(node["tmp"]["fonts"][0]["file"], "b.asset")
            self.assertEqual(len(node["tmp"]["fonts"][0]["sha256"]), 64)

    def test_clusters_and_break_rules(self):
        family = "👩‍👩‍👦"
        flag = "🇨🇦"
        accent = "e\u0301"
        self.assertEqual(list(clusters(family + flag + accent)), [family, flag, accent])
        for c in (family, flag, accent):
            _, _, lines, _ = measure_lines({"m_text": c * 2}, 1, 1, None, [], "")
            self.assertEqual([str(line[0][0]) for line in lines], [c, c])
        atlas = Mock()
        atlas.advance.return_value = 10

        def split(text, width=20):
            _, _, lines, _ = measure_lines(
                dict(m_text=text, _preview_style=dict(atlas=atlas)),
                width,
                1,
                None,
                [],
                "",
            )
            return ["".join(c for c, *_ in line) for line in lines]

        self.assertEqual(split("水平，线"), ["水", "平，", "线"])
        self.assertEqual(split("水（平）线", 30), ["水", "（平）", "线"])
        self.assertEqual(split("A\u00a0B"), ["A\u00a0B"])
        self.assertEqual(split("AB\u200bCD"), ["AB", "CD"])
        self.assertEqual(split("a-bbb", 30), ["a-", "bbb"])
        self.assertFalse(break_strength("a", "x", dict(noStart="x")))

    def test_name_matrix(self):
        for text in (
            "",
            "Player1",
            "[123]联盟 VERY_LONG_NAME" * 2,
            "名字\nPlayer 22",
            "👨‍👩‍👧‍👦#1",
        ):
            with self.subTest(text=text):
                node = {}
                result = layout_text(
                    dict(m_text=text, m_HorizontalAlignment=4),
                    80,
                    64,
                    1,
                    None,
                    [],
                    "",
                    node,
                )
                self.assertEqual(len(result[2]), node["tmp"]["lines"])
                self.assertEqual(
                    sum(len(line) for line in result[2]), node["tmp"]["clusters"]
                )
