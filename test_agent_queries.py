import json, unittest, tempfile
from pathlib import Path
from argparse import Namespace
from atlas_project import run
from atlas_focus import limit_rows, encode


class TestQueries(unittest.TestCase):
    def test_inspect_changes_and_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = Path(__file__).resolve().parent / "examples/orbit"
            manifest = base / "input.json"
            manifest.write_bytes((root / "suite.json").read_bytes())
            a = Namespace(
                config=base / "config.json",
                command="init",
                root=root,
                manifest=manifest,
                output=base / "output",
            )
            run(a)
            a.command = "verify"
            a.force = False
            a.detail = "focus"
            a.limit = 3
            a.offset = 0
            a.budget = 800
            first = run(a)
            self.assertEqual(len(first["items"]), 1)
            self.assertLessEqual(len(encode(first).encode()), 800)
            a.command = "inspect"
            a.fields = "path,fileID"
            a.case = "orbit"
            a.size = "480x800"
            a.match = "Panorama"
            self.assertEqual(set(run(a)["nodes"][0]), {"path", "fileID"})
            a.fields = "sourceChain"
            self.assertEqual(
                run(a)["nodes"][0]["sourceChain"],
                [dict(fileID="20", prefab="Assets/Orbit.prefab", line=18, classID=1)],
            )
            data = json.loads(manifest.read_bytes())
            data["cases"][0]["fillRoot"] = False
            manifest.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "Stale"):
                run(a)
            a.history = True
            self.assertTrue(run(a)["stale"])

    def test_budget(self):
        for invalid in (-1, 0, 600):
            with self.assertRaises(ValueError):
                limit_rows({"x": [1]}, "x", 0, invalid)
        out = limit_rows({"x": ["猫" * 100] * 10, "failed": 1}, "x", 0, 10, 500)
        self.assertEqual(out["failed"], 1)
        self.assertEqual(out["remaining"], 9)
        self.assertEqual(out["next"], 1)

    def test_watch_emits_first_run(self):
        import io, contextlib
        from atlas_session import watch

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = Path(__file__).resolve().parent / "examples/orbit"
            a = Namespace(
                config=base / "config.json",
                command="init",
                root=root,
                manifest=root / "suite.json",
                output=base / "output",
                interval=0.2,
                runs=1,
            )
            run(a)
            a.command = "plan"
            self.assertEqual(run(a)["frames"], 2)
            log = io.StringIO()
            with contextlib.redirect_stdout(log):
                watch(a)
            self.assertEqual(json.loads(log.getvalue())["counts"]["frames"], 2)
