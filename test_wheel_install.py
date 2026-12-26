import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from atlas_wheel import build_wheel
from viewportatlas import VERSION


class WheelTests(unittest.TestCase):
    def test_portable_wheel_without_private_adapters_or_readme(self):
        with TemporaryDirectory() as folder:
            base = Path(folder) / "带 空格"
            path = base / build_wheel(base)
            with ZipFile(path) as wheel:
                files = wheel.namelist()
                self.assertFalse(
                    any("libra" in name or name.endswith(".md") for name in files)
                )
                entry = next(n for n in files if n.endswith("entry_points.txt"))
                self.assertIn(b"va = viewportatlas:main", wheel.read(entry))
                wheel.extractall(base)
            run = subprocess.check_output(
                [sys.executable, "-B", "-m", "viewportatlas", "--version"],
                cwd=base,
                text=True,
            )
            self.assertEqual(run.strip(), VERSION)
            root = base / "viewportatlas/examples/orbit"
            cfg = base / "project.json"
            cfg.write_text(
                json.dumps(
                    dict(
                        root=str(root),
                        output=str(base / "results"),
                        manifest=str(root / "suite.json"),
                    )
                )
            )
            report = subprocess.check_output(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "viewportatlas",
                    "scan",
                    "--config",
                    str(cfg),
                ],
                cwd=base,
            )
            parsed = json.loads(report.decode("utf8"))
            self.assertEqual(parsed["selected"], 1)
            self.assertIn("带 空格", parsed["report"])
