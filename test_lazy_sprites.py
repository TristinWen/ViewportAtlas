from pathlib import Path
import unittest, tempfile
from unittest.mock import patch
from offline_assets import AssetIndex
from offline_text import layout_text


class SpriteSheetReuse(unittest.TestCase):
    def test_deferred_override_replays_dependencies(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "Assets").mkdir()
            index = AssetIndex(root)
            sheet = root / "Assets/Sheet.asset"

            def decode(guid):
                index.dependencies.add(sheet)
                return {"7": root / "Assets/sample.png"}

            data = dict(
                m_text="label",
                m_spriteAsset=dict(guid="a" * 32),
                m_fontSize=23,
                m_isRichText=1,
            )
            with patch.object(index, "inline_sprites", side_effect=decode) as read:
                data["_preview_style"] = index.text_style(data)
                layout_text(data, 256, 64, 1, None, [], "Title", {})
                read.assert_not_called()
                for _ in range(2):
                    index.dependencies.clear()
                    layout_text(
                        dict(data, m_text="<sprite=7>"),
                        256,
                        64,
                        1,
                        None,
                        [],
                        "Title",
                        {},
                    )
                    self.assertIn(sheet, index.dependencies)
                self.assertEqual(read.call_count, 1)
