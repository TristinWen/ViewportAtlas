import unittest
from PIL import Image
from offline_blend import check_contrast


class Contrast(unittest.TestCase):
    def test_solid_and_transparent(self):
        fg = Image.new("RGBA", (3, 3), "black")
        fg.putpixel((1, 1), (0, 0, 0, 1))
        node = {}
        for bg, status in [
            ("white", "ok"),
            ("black", "low"),
            ((255, 255, 255, 128), "review"),
        ]:
            canvas = Image.new("RGBA", (5, 5), bg)
            previous = canvas.tobytes()
            check_contrast(node, canvas, fg, (1, 1), (0, 0, 3, 3), True, 4.5)
            self.assertEqual(node["contrast"]["status"], status)
            self.assertEqual(previous, canvas.tobytes())
            if status == "ok":
                self.assertEqual(node["contrast"]["ratioP10"], 21)
                self.assertEqual(node["contrast"]["samplePixels"], 8)
