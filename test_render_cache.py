from pathlib import Path
import tempfile
import unittest
from PIL import Image
from offline_assets import AssetIndex
from offline_text import paint_text
from offline_sprite import sampled_texture


class Cache(unittest.TestCase):
    def test_raw_import_reuses_only_unmodified_pixels_on_same_platform(self):
        with tempfile.TemporaryDirectory() as tmp:
            idx = AssetIndex(tmp)
            source = Path(tmp) / "raw.png"
            image = Image.new("RGBA", (20, 8), "red")
            image.paste("blue", (10, 0, 20, 8))
            image.save(source)

            def sample(x, width):
                return sampled_texture(
                    idx,
                    source,
                    (width, 8),
                    dict(m_Texture={}, m_UVRect=dict(x=x, y=0, width=0.5, height=1)),
                    1,
                    [],
                    "Panel",
                    dict(x=0.5, y=0.5),
                    100,
                )

            sample(0, 10).putalpha(0)
            self.assertEqual(sample(0.5, 16).getpixel((8, 4)), (0, 0, 255, 255))
            self.assertEqual(idx.texture_info[source]["sourceSize"], (20, 8))
            self.assertEqual(idx.raw_cache.hits, 1)
            idx.platform = "Android"
            sample(0, 11)
            self.assertEqual(idx.raw_cache.hits, 1)
            self.assertEqual(idx.raw_cache.misses, 2)

    def test_moving_uv_window_reuses_taps_without_seams(self):
        from offline_sprite import tiled_window, sample_uv
        from offline_assets import ElementCache

        cache = ElementCache(True, "bytes", 8 * 1024 * 1024)
        source = Image.effect_noise((127, 67), 80).convert("RGBA")
        size = (850, 600)
        uv = dict(x=-1, y=0, width=3, height=1)
        args = (source, size, uv, (0, 2), Image.Resampling.BILINEAR)
        full = sample_uv(*args)
        for box in ((51, 27, 610, 480), (83, 68, 850, 600)):
            actual = tiled_window(*args, box, cache, "source")
            self.assertEqual(actual.tobytes(), full.crop(box).tobytes())
            actual.putalpha(0)
        self.assertGreater(cache.hits, 0)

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
