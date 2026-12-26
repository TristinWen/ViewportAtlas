import struct
import tempfile
import unittest
from pathlib import Path
from PIL import Image
from offline_sprite import texture, decoder_support


class Decoders(unittest.TestCase):
    def test_merged_psd_and_tga(self):
        formats = decoder_support()
        self.assertIn(".dds", formats)
        self.assertIn(".psd", formats)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for ext in (".psd", ".tga"):
                if formats[ext] is None:
                    continue
                file = folder / ("image" + ext)
                if ext == ".psd":
                    header = struct.pack(">4sH6xHIIHH", b"8BPS", 1, 3, 1, 2, 8, 3)
                    file.write_bytes(header + bytes(14) + bytes([255, 0, 0, 0, 0, 255]))
                else:
                    image = Image.new("RGB", (2, 1), "red")
                    image.putpixel((1, 0), (0, 0, 255))
                    image.save(file)
                info = {}
                result = texture(file, (2, 1), {}, 1, [], "", info=info)
                self.assertEqual(result.getpixel((0, 0)), (255, 0, 0, 255))
                self.assertEqual(result.getpixel((1, 0)), (0, 0, 255, 255))
                self.assertEqual(info["decoder"], formats[ext])
