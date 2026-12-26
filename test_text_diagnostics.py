import tempfile
import unittest
from offline_text import paint_text
from offline_assets import AssetIndex


class Diagnostics(unittest.TestCase):
    def test_replayed_warnings_refer_to_the_current_instance(self):
        with tempfile.TemporaryDirectory() as tmp:
            style = AssetIndex(tmp).text_style({})
            for path in ("First", "Second"):
                notes = []
                data = dict(
                    _preview_style=style,
                    m_text="<xyz>Player",
                    m_fontSize=20,
                    m_enableWordWrapping=False,
                )
                paint_text(data, (20, 20), 1, None, notes, path)
                self.assertTrue(all(item.details["path"] == path for item in notes))
                self.assertTrue(
                    {"unsupported", "font-fallback", "text-overflow"}.issubset(
                        {n.details["code"] for n in notes}
                    )
                )
