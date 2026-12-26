from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import os

from atlas_memory import MemoryBudget, RssSampler, process_bytes


class ProcessMemory(TestCase):
    def test_bounded_concurrency(self):
        with patch("atlas_memory.available_bytes", return_value=1 << 30):
            self.assertEqual(MemoryBudget(4).limit(500_000), 4)
            self.assertEqual(MemoryBudget(4).limit(3_000_000, compare=True), 1)
            self.assertEqual(MemoryBudget(4).limit(15_000_000), 1)
        for available in (None, 0, 128 << 20):
            with patch("atlas_memory.available_bytes", return_value=available):
                self.assertEqual(MemoryBudget(4).limit(2_000_000), 1)

    def test_sampler_lifetime_and_cleanup(self):
        before = process_bytes()[1]
        with RssSampler() as sample:
            sample.sample()
        self.assertFalse(sample.worker.is_alive())
        if before is not None:
            self.assertGreaterEqual(process_bytes()[1], before)
            self.assertGreater(sample.peak, 0)

    def test_serial_pressure_preserves_artifacts(self):
        from atlas_suite import execute, read

        root = Path(__file__).resolve().parent / "examples/orbit"
        with TemporaryDirectory() as directory:
            dest = Path(directory)
            with patch.dict(os.environ, VIEWPORTATLAS_HOME=str(dest / "cache")):
                def render(name, memory):
                    out = dest / name
                    with patch("atlas_memory.available_bytes", return_value=memory):
                        execute(root, root / "suite.json", out, "offline", workers=4)
                    perf = read(out / "performance.json")["memory"]
                    files = [p.read_bytes() for p in sorted(out.glob("*/*/offline.*"))
                             if p.suffix in (".png", ".json")]
                    return perf, files

                high, reference = render("parallel", 16 << 30)
                low, serial = render("serial", 5 << 20)
                self.assertEqual((high["minimumLimit"], low["minimumLimit"]), (4, 1))
                self.assertEqual((len(reference), low["serialFrames"]), (4, 2))
                self.assertEqual(reference, serial)

    def test_extended_probe_reports_rss_and_shared_image_change(self):
        from atlas_benchmark import measure

        root = Path(__file__).resolve().parent / "examples/orbit"
        result = measure(root, root / "suite.json", {}, extended=True)
        self.assertTrue(result["identical"])
        self.assertEqual(result["stages"]["sharedImage"]["last"]["rendered"], 2)
        self.assertEqual(result["stages"]["warm"]["last"]["rendered"], 0)
        self.assertEqual(result["stages"]["sharedImage"]["last"]["workload"],
                         "orbit-shared-texture")
        for name in ("cold", "warm", "force", "edited", "sharedImage"):
            stage = result["stages"][name]
            self.assertIn("sampledPeakRssBytes", stage)
            self.assertIn("peakProcessBytes", stage["last"])
