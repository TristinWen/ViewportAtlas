from pathlib import Path
import unittest, tempfile, json, shutil
from atlas_suite import execute
from atlas_transaction import exclusive


class TransactionTests(unittest.TestCase):
    def test_failed_rerun_preserves_all_published_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            out = root / "out"
            shutil.copytree(
                Path(__file__).parent / "examples/orbit/Assets", root / "Assets"
            )
            manifest = root / "test.json"
            cases = [dict(id=i, host="Assets/Orbit.prefab") for i in ("A", "B")]

            def run():
                manifest.write_text(json.dumps(dict(sizes=["240x400"], cases=cases)))
                return execute(root, manifest, out, "offline")

            run()
            paths = [out / "suite.json", *list((out / "A").rglob("offline.*"))]
            before = [p.read_bytes() for p in paths]
            cases[0]["fillRoot"] = False
            cases[1]["host"] = "Assets/Bad.prefab"
            (root / "Assets/Bad.prefab").write_text("invalid")
            with self.assertRaisesRegex(ValueError, "failed"):
                run()
            self.assertEqual([p.read_bytes() for p in paths], before)
            self.assertEqual(
                json.loads((out / "failures.json").read_text())[0]["case"], "B"
            )
            with exclusive(out), self.assertRaisesRegex(ValueError, "in use"):
                run()

    def test_recovered_texture_and_builtin(self):
        from offline_assets import AssetIndex

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            src = Path(__file__).resolve().parent / "examples/orbit"
            shutil.copytree(src / "Assets", root / "Assets")
            image = root / "Assets/Aster.png"
            data = image.read_bytes()
            image.unlink()

            def run():
                return execute(root, src / "suite.json", root / "out", "offline")[
                    "offlineRendered"
                ]

            self.assertEqual(run(), 2)
            self.assertEqual(run(), 0)
            image.write_bytes(data)
            self.assertEqual(run(), 2)
            self.assertEqual(run(), 0)
            idx = AssetIndex(root)
            idx.get("0000000000000000e000000000000000")
            self.assertFalse(idx.dependencies)
