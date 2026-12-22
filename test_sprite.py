import unittest
from PIL import Image
from offline_sprite import sliced
from test_offline import CARD
from offline_ui import Preview
import tempfile
from pathlib import Path


class SpriteTests(unittest.TestCase):
    def test_shared_seam(self):
        src = Image.new("RGBA", (4, 4), "red")
        out = sliced(src, (40, 30), (2, 2, 2, 2), 1, True)
        self.assertEqual(out.getpixel((20, 15)), (255, 0, 0, 255))
        self.assertEqual(out.getpixel((20, 1)), (255, 0, 0, 255))
        self.assertEqual(
            sliced(src, (40, 30), (2, 2, 2, 2), 1, False).getpixel((20, 15))[3], 0
        )

    def test_raw_texture(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "Assets"
            folder.mkdir()
            path = folder / "Panel.prefab"
            guid = "c" * 32
            path.write_text(
                CARD.replace("fe87c0e1cc204ed48ad3b37840f39efc", "unknown")
                + "  m_Texture: {fileID: 2800000, guid: "
                + guid
                + "}\n  m_UVRect: {x: 0, y: 0, width: 1, height: 1}\n"
            )
            Image.new("RGBA", (4, 4), (82, 0, 0, 255)).save(folder / "panel.png")
            (folder / "panel.png.meta").write_text("guid: " + guid)
            im, warnings, _ = Preview(root, path).draw(100, 60)
            self.assertEqual(im.getpixel((50, 30)), (82, 0, 0, 255))
            self.assertFalse(warnings)
