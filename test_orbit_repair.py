import unittest
import os
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path

from atlas_demo import repair_demo


class OrbitRepairTests(unittest.TestCase):
    def test_reproducible_out_of_frame_to_visible(self):
        root = Path(__file__).resolve().parent / "examples/orbit"
        path = root / "Assets/Orbit.prefab"
        original = path.read_bytes()
        with (
            TemporaryDirectory() as tmp,
            patch.dict(os.environ, VIEWPORTATLAS_HOME=str(Path(tmp) / "cache")),
        ):
            result = repair_demo(root, Path(tmp) / "demo")["repair"]
            self.assertEqual(result["before"]["issues"], ["offscreen"])
            self.assertFalse(result["after"]["issues"])
            self.assertTrue(Path(result["comparison"]).is_file())
            self.assertEqual(path.read_bytes(), original)
