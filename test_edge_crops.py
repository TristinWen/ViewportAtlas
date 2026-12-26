from pathlib import Path
import tempfile, unittest
from PIL import Image
from atlas_checks import ReviewFrames, evidence


class EdgeCrops(unittest.TestCase):
    def test_same_pixels_with_and_without_memory_budget(self):
        im = Image.new("RGBA", (1000, 800), "green")
        im.paste("red", (10, 0, 100, 100))
        frame = ("case", "1000x800")
        items = [
            dict(rect=[-15, 10, 50, 30]),
            dict(rect=[913, 789, 180, 56]),
            dict(rect=[1, 1, 55, 55]),
        ]
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            im.save(folder / "offline.png")

            def pixels(crops):
                evidence(folder, items, crops)
                return [(folder / item["crop"]).read_bytes() for item in items]

            reference = pixels(None)
            cache = ReviewFrames()
            cache.remaining = 25000
            cache.remember(frame, im, items)
            self.assertEqual(cache.count, 1)
            self.assertEqual(pixels(cache.crops[frame]), reference)
