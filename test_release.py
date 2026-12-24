import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from argparse import Namespace
from PIL import Image
from atlas_guard import protect, budget
from atlas_project import run
from atlas_checks import detect
from atlas_quality import confidence
from atlas_report import publish
from atlas_setup import discover, locate
from atlas_suite import execute
from compare_ui import structural_similarity

ORBIT = Path(__file__).resolve().parent / "examples/orbit"


class Release(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()

    def test_demo_baseline(self):
        args = Namespace(
            command="demo", config=self.tmp / "config", output=self.tmp / "demo"
        )
        result = run(args)
        self.assertEqual((result["frames"], result["rendered"]), (2, 2))
        self.assertIn("Orbit/Panorama", Path(result["html"]).read_text("utf8"))
        self.assertEqual(run(args)["checked"], 0)

    def test_guard(self):
        for name in ("Assets", "Packages", "ProjectSettings", ".git"):
            with self.assertRaises(ValueError):
                protect(self.tmp, self.tmp / name / "new.png")
        with self.assertRaises(ValueError):
            budget(1000, [(3000, 2000)])
        budget(100, [(2436, 2100)] * 6)

    def test_init(self):
        self.assertEqual(locate(ORBIT / "Assets"), ORBIT)
        config = self.tmp / "ui.json"
        args = Namespace(
            command="init",
            root=ORBIT,
            manifest=None,
            config=config,
            output=self.tmp / "out",
            size=["100x200", "200x100"],
            limit=1,
            match="orb",
        )
        self.assertEqual(run(args)["frames"], 2)
        args.command = "benchmark"
        stats = run(args)
        self.assertTrue(stats["identical"])
        self.assertEqual(stats["rerendered"], 0)
        self.assertFalse(args.output.exists())

    def test_failed_case(self):
        assets = self.tmp / "Assets"
        assets.mkdir()
        (assets / "bad.prefab").write_text("broken")
        (assets / "good.prefab").write_bytes(
            (ORBIT / "Assets/Orbit.prefab").read_bytes()
        )
        manifest = self.tmp / "cases.json"
        manifest.write_text(
            json.dumps(
                dict(
                    sizes=["120x200"],
                    cases=[
                        dict(id=name, host=f"Assets/{name}.prefab")
                        for name in ("bad", "good")
                    ],
                )
            )
        )
        out = self.tmp / "out"
        with self.assertRaisesRegex(ValueError, "1 failed"):
            execute(self.tmp, manifest, out, "offline")
        self.assertTrue((out / "good/120x200/offline.png").is_file())
        self.assertFalse((out / "verified.json").exists())

    def test_visible_scroll_content(self):
        node = dict(
            path="row",
            fileID=1,
            graphic="text",
            rect=[0, 120, 40, 20],
            scrollAxes=(False, True),
            clip=[0, 0, 100, 100],
            interactive=True,
        )
        frame = dict(nodes=[node], warnings=["row: approximate text exceeds rect"])
        self.assertEqual(detect(frame, 100, 100, {}), [])
        node["rect"][1] = 10
        self.assertEqual(detect(frame, 100, 100, {})[0]["kind"], "text-overflow")

    def test_escaped_report(self):
        html = publish(
            self.tmp,
            [],
            [
                dict(
                    priority="high",
                    kind="bounds",
                    case="case",
                    path="<script>",
                    fileID=1,
                    sizes=["1x2"],
                )
            ],
        )
        self.assertIn("&lt;script&gt;", Path(html).read_text("utf8"))

    def test_confidence(self):
        stats = confidence(
            [dict(graphic="text", hidden=True)],
            ["unresolved child", "unsupported material", "fallback"],
        )
        self.assertEqual(stats["visibleGraphics"], 0)
        self.assertEqual(len(stats["warnings"]), 3)

    def test_ssim(self):
        a = Image.new("RGB", (17, 259), "white")
        b = Image.new("RGB", a.size)
        self.assertEqual(structural_similarity(a, a, a.getbbox()), 1)
        self.assertLess(structural_similarity(a, b, a.getbbox()), 0.01)
