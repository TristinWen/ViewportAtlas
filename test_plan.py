import tempfile, unittest
from pathlib import Path
from composition_plan import operations, unity_path


class Plan(unittest.TestCase):
    def test_nested(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            pkg = root / "Packages/game"
            pkg.mkdir(parents=True)
            (pkg / "package.json").write_text('{"name":"com.game"}')
            (pkg / "row.prefab").touch()
            spec = dict(mount="Content", prefab="Packages/game/row.prefab")
            data = dict(
                composition=[
                    dict(
                        spec,
                        children=[dict(spec, nodes={"Title": "test"})],
                        fitHeight={"from": "Content"},
                    )
                ]
            )
            plan = operations(root, data, 100, 100)
            self.assertEqual(
                [o[0] for o in plan], ["mount", "mount", "text", "pop", "fit", "pop"]
            )
            self.assertEqual(plan[0][2], "Packages/com.game/row.prefab")
            with self.assertRaises(ValueError):
                unity_path(root, "../missing")

    def test_screen(self):
        data = dict(
            overrides=[dict(path="Title", when=dict(width=100), scale=[0.8, 0.8, 1])]
        )
        self.assertFalse(operations(None, data, 101, 60))
        self.assertEqual(
            operations(None, data, 100, 60)[0][:3], ["rect", "Title", "scale"]
        )

    def test_batch_source(self):
        from native_batch import source

        with tempfile.TemporaryDirectory() as d:
            code = source(Path(d))
            self.assertNotRegex(code, r"__[A-Z]+__")
            self.assertIn("ClosePreviewScene", code)
            self.assertIn("jobs.Length", code)
