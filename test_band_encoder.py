from pathlib import Path
import tempfile, unittest
from PIL import Image
from atlas_png import encode, track


class BandTests(unittest.TestCase):
    def test_every_decoded_channel_is_preserved(self):
        with tempfile.TemporaryDirectory() as dest:
            for color in [(33, 46, 61), (0, 5, 9, 0), (42, 33, 8, 111)]:
                for w, h, spans in [
                    (301, 2002, [(0, 1), (7, 93), (8, 9), (150, 420), (1987, 2002)]),
                    (45, 321, [(145, 156)]),
                    (71, 131, [(0, 131)]),
                ]:
                    im = Image.new("RGBA", (w, h), color)
                    for start, end in spans:
                        pix = Image.effect_noise((w, end - start), 70)
                        im.paste(Image.merge("RGBA", (pix, pix, pix, pix)), (0, start))
                    track(im, color, spans)
                    p = Path(dest) / "out.png"
                    self.assertEqual(
                        encode(im, p),
                        "standard"
                        if len(spans) == 1 and spans[0][0] == 0
                        else "sparse",
                    )
                    with Image.open(p) as decoded:
                        self.assertEqual(decoded.tobytes(), im.tobytes())
