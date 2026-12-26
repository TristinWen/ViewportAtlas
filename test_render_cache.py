from pathlib import Path
import tempfile
import unittest
from PIL import Image
from offline_assets import AssetIndex
from offline_text import paint_text
from offline_sprite import sampled_texture


class Cache(unittest.TestCase):
    def test_pixel_identity_and_reclamation(self):
        with tempfile.TemporaryDirectory() as tmp:
            idx = AssetIndex(tmp)
            idx.measures.max_entries = idx.samples.max_entries = 1
            source = Path(tmp) / "panel.png"
            Image.new("RGBA", (4, 4), (6, 7, 8, 9)).save(source)

            def render(width):
                label = dict(
                    m_text="<color=#acf>Long Player 1</color><ignored>",
                    m_fontSize=20,
                    m_enableWordWrapping=False,
                    m_overflowMode=1,
                )
                label["_preview_style"] = idx.text_style(label)
                diagnostics = {}
                warnings = []
                panel = sampled_texture(
                    idx,
                    source,
                    (width, 42),
                    {},
                    1,
                    warnings,
                    "Panel",
                    dict(x=0.5, y=0.5),
                    100,
                )
                text = paint_text(
                    label,
                    (width, 42),
                    1,
                    None,
                    warnings,
                    "Name",
                    diagnostics=diagnostics,
                )
                panel.alpha_composite(text)
                return panel.tobytes(), warnings, diagnostics

            first = render(45)
            self.assertEqual(render(45), first)
            render(140)
            for stats in idx.render_cache_stats().values():
                self.assertEqual(
                    (
                        stats["entries"],
                        stats["hits"],
                        stats["misses"],
                        stats["evictions"],
                    ),
                    (1, 1, 2, 1),
                )
            idx.measures.enabled = idx.samples.enabled = False
            self.assertEqual(render(45), first)
            self.assertEqual(idx.render_cache_stats()["text"]["misses"], 3)
            self.assertTrue(any("Name:" in w for w in first[1]))
