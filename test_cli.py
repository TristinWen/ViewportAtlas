import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from test_offline import CARD


class CliTests(unittest.TestCase):
    def test_package_override(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            host = root / "Packages/demo/Card.prefab"
            host.parent.mkdir(parents=True)
            host.write_text(CARD)
            data = root / "rules.json"
            data.write_text(
                json.dumps({"overrides": [{"path": "Card", "sizeDelta": [8, 8]}]})
            )
            script = Path(__file__).with_name("viewportatlas.py").resolve()
            for command in ("render", "batch", "capture"):
                cmd = [
                    sys.executable,
                    "-B",
                    script,
                    command,
                    "--root",
                    root,
                    "--host",
                    host.parent if command == "batch" else host,
                    "--size",
                    "100x60",
                    "--json",
                    "--output",
                    "out" if command == "batch" else "test.png",
                ]
                if command != "capture":
                    cmd.extend(["--data", data])
                result = subprocess.run(cmd, cwd=root, capture_output=True)
                if command == "capture":
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("Assets", json.loads(result.stderr)["error"])
                    continue
                self.assertEqual(result.returncode, 0, result.stderr)
                with Image.open(root / json.loads(result.stdout)[0]["path"]) as image:
                    self.assertEqual(image.getbbox(), (48, 23, 56, 31))

    def test_standalone(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            host = root / "Assets" / "Card.prefab"
            host.parent.mkdir()
            host.write_text(CARD)
            script = Path(__file__).with_name("viewportatlas.py").resolve()
            cmd = [
                sys.executable,
                "-B",
                script,
                "render",
                "--root",
                root,
                "--host",
                "Assets/Card.prefab",
                "--size",
                "100x60",
                "--size",
                "60x100",
                "--json",
                "--output",
                "previews",
            ]
            result = subprocess.run(cmd, cwd=root, capture_output=True, check=True)
            rows = json.loads(result.stdout)
            self.assertEqual(len(rows), 2)
            for row, expected in zip(rows, [(100, 60), (60, 100)]):
                self.assertEqual(row["source"], "offline-estimate")
                with Image.open(root / row["path"]) as image:
                    self.assertEqual(image.size, expected)
            host.rename(root / "Card.prefab")
            cmd[7] = "Card.prefab"
            failure = subprocess.run(cmd, cwd=root, capture_output=True)
            self.assertNotEqual(failure.returncode, 0)
            self.assertIn("Assets", json.loads(failure.stderr)["error"])

    def test_configurable_batch(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "Assets").mkdir()
            (root / "Assets/Card.prefab").write_text(CARD)
            (root / "Assets/Bad.prefab").write_text("invalid")
            (root / "config.json").write_text(
                json.dumps(
                    dict(
                        reference=[50, 100],
                        profiles={
                            "Test": [
                                ["p", 100, 200, "portrait"],
                                ["l", 200, 100, "landscape"],
                            ]
                        },
                    )
                )
            )
            script = Path(__file__).with_name("viewportatlas.py").resolve()
            result = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    script,
                    "batch",
                    "--root",
                    ".",
                    "--host",
                    "Assets",
                    "--profile",
                    "Test",
                    "--config",
                    "config.json",
                    "--output",
                    "out",
                    "--json",
                ],
                cwd=root,
                capture_output=True,
            )
            self.assertEqual(result.returncode, 1)
            rows = json.loads(result.stdout)
            self.assertEqual(len(rows), 3)
            self.assertIn("error", rows[0])
            with Image.open(root / "out/Card/Card-200x100.png") as im:
                x, y, r, b = im.getbbox()
                self.assertEqual((r - x, b - y), (20, 40))
