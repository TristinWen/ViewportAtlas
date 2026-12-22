import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from test_offline import CARD


class CliTests(unittest.TestCase):
    def test_standalone(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            host = root / "Assets" / "Card.prefab"
            host.parent.mkdir()
            host.write_text(CARD)
            script = Path(__file__).with_name("viewportatlas.py").resolve()
            cmd = [sys.executable, "-B", script, "render", "--root", root,
                   "--host", "Assets/Card.prefab", "--size", "100x60", "--size", "60x100",
                   "--json", "--output", "previews"]
            result = subprocess.run(cmd, cwd=root, capture_output=True, check=True)
            rows = json.loads(result.stdout)
            self.assertEqual(len(rows), 2)
            for row, expected in zip(rows, [(100,60),(60,100)]):
                self.assertEqual(row["source"], "offline-estimate")
                with Image.open(root / row["path"]) as image:
                    self.assertEqual(image.size, expected)
            host.rename(root / "Card.prefab")
            cmd[7] = "Card.prefab"
            failure = subprocess.run(cmd, cwd=root, capture_output=True)
            self.assertNotEqual(failure.returncode, 0)
            self.assertIn("Assets", json.loads(failure.stderr)["error"])
