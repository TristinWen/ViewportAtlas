import unittest, tempfile
from pathlib import Path
from PIL import Image
from offline_ui import Preview
from test_offline import CARD


class PackageTests(unittest.TestCase):
    def test_external_vertical_list(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            pkg = root / "Packages"
            pkg.mkdir()
            asset = pkg / "Card.prefab"
            asset.write_text(CARD)
            v = Preview(root, asset)
            v.configure(
                {
                    "repeaters": [
                        dict(
                            container="Card",
                            template="Packages/Card.prefab",
                            items=[{}, {}],
                            layout=dict(axis="vertical", spacing=3),
                        )
                    ]
                }
            )
            _, _, nodes = v.draw(100, 101)
            self.assertEqual(nodes[0]["rect"][3], 43)
            self.assertEqual(nodes[2]["rect"][1] - nodes[1]["rect"][1], 23)

    def test_package_image_and_template(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            pkg = root / "Packages" / "demo"
            pkg.mkdir(parents=True)
            asset = pkg / "Card.prefab"
            asset.write_text(CARD)
            image = pkg / "test.png"
            Image.new("RGBA", (4, 4), "red").save(image)
            v = Preview(root, asset)
            v.groups[1] = {}
            v.configure(
                {
                    "repeaters": [
                        dict(
                            container="Card",
                            template="Packages/demo/Card.prefab",
                            items=[dict(Card=dict(image="Packages/demo/test.png"))],
                        )
                    ]
                }
            )
            self.assertEqual(v.repeaters[1][1][0][1], image.resolve())
            image.rename(root / "outside.png")
            with self.assertRaises(ValueError):
                v.image_override(1, dict(image="Packages/demo/../../outside.png"))
