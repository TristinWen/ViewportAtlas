import unittest, tempfile, json
from unittest.mock import patch
from pathlib import Path
from atlas_suite import execute
from test_offline import CARD
from PIL import Image


class SuiteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root / "Assets").mkdir()
        self.manifest = self.root / "suite.json"
        self.out = self.root / "out"
        self.cases = []
        for n in ("A", "B"):
            host = f"Assets/{n}.prefab"
            (self.root / host).write_text(CARD)
            self.cases.append(dict(id=n, host=host, fillRoot=False))
        self.write()

    def write(self):
        self.manifest.write_text(
            json.dumps(
                dict(reference="60x100", sizes=["60x100", "100x60"], cases=self.cases)
            )
        )

    def fake(self, root, frames, folder):
        for i, (_, _, w, h, ref, fill, *_) in enumerate(frames):
            p = folder / f"{i}.png"
            im = Image.new("RGB", (w, h))
            im.putpixel((1, 1), (255, 0, 0))
            im.save(p)
            reference = ref[::-1] if w >= h else ref
            editor = dict(
                context="isolated-preview",
                reference=reference,
                fillRoot=fill,
                scale=min(w / reference[0], h / reference[1]),
                rootSize=[w, h],
            )
            p.with_suffix(".json").write_text(json.dumps(dict(boxes=[], editor=editor)))
            yield p, p.with_suffix(".json")

    def test_batches(self):
        with patch("native_batch.capture_batch", side_effect=self.fake) as cap:
            result = execute(self.root, self.manifest, self.out, chunk=3)
            self.assertEqual(cap.call_count, 2)
            self.assertEqual(result["frames"], 4)
            self.assertEqual(result["agreement"]["tmp"]["compared"], 0)
            self.assertEqual(result["agreement"]["total"], 0)
            self.assertTrue((self.out / "B/100x60/metrics.json").exists())

    def test_invalid(self):
        self.cases[0]["id"] = "../bad"
        self.write()
        with self.assertRaises(ValueError):
            execute(self.root, self.manifest, self.out)

    def test_guid_cache(self):
        from offline_assets import AssetIndex
        import os

        with patch.dict(os.environ, VIEWPORTATLAS_HOME=str(self.root / "cache")):
            meta = self.root / "Assets/A.prefab.meta"
            meta.write_text("guid: " + "a" * 32)
            first = AssetIndex(self.root)
            first.start_index()
            self.assertTrue(first.get("a" * 32))
            first.flush_index()
            second = AssetIndex(self.root)
            second.start_index()
            second.remaining = iter([])
            self.assertEqual(second.get("a" * 32), self.root / "Assets/A.prefab")
            meta.write_text("guid: " + "b" * 32)
            third = AssetIndex(self.root)
            third.start_index()
            self.assertFalse(third.get("a" * 32))

    def test_incremental(self):
        with patch("native_batch.capture_batch", side_effect=self.fake):

            def run(**kw):
                return execute(self.root, self.manifest, self.out, **kw)

            run()
            self.assertEqual(
                run()["cacheHits"], {"offline": 4, "unity": 4, "compare": 4}
            )
            self.cases[0]["data"] = {
                "overrides": [
                    dict(path="Card", when=dict(width=100), scale=[0.8, 0.8, 1])
                ]
            }
            self.write()
            change = run()
            self.assertEqual(
                (change["offlineRendered"], change["unityCaptured"]), (1, 1)
            )
            (self.root / "Assets/B.prefab").write_text(CARD + "\n")
            self.assertEqual(run()["offlineRendered"], 2)
            (self.out / "A/60x100/unity.png").write_bytes(b"bad")
            repair = run()
            self.assertEqual(
                (repair["offlineRendered"], repair["unityCaptured"]), (0, 1)
            )
            self.assertEqual(run(force=True)["unityCaptured"], 4)

    def test_png_error_does_not_publish_stamp(self):
        with patch("PIL.Image.Image.save", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                execute(self.root, self.manifest, self.out, backend="offline")
        self.assertFalse(list(self.out.rglob("offline.stamp")))

    def test_cached_unity_frame_does_not_reopen_offline_png(self):
        with patch("native_batch.capture_batch", side_effect=self.fake):
            execute(self.root, self.manifest, self.out, backend="unity")
        with patch("atlas_suite.Image.open", wraps=Image.open) as opened:
            stats = execute(self.root, self.manifest, self.out)
        self.assertEqual(stats["unityCaptured"], 0)
        self.assertTrue(
            all(call.args[0].name == "unity.png" for call in opened.call_args_list)
        )
        self.assertEqual(
            execute(self.root, self.manifest, self.out)["cacheHits"]["compare"], 4
        )
