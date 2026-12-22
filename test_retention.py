import os, tempfile, unittest
from unittest.mock import patch
from pathlib import Path
from output_retention import retain


class RetentionTests(unittest.TestCase):
    def test_only_retire_unchanged_owned_visuals(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, VIEWPORTATLAS_HOME=tmp),
        ):
            root = Path(tmp).resolve() / "out"
            root.mkdir()
            old, page, edited, other, current, fixture = [
                root / n
                for n in (
                    "old.png",
                    "old.html",
                    "edited.png",
                    "other.jpg",
                    "now.png",
                    "mock.json",
                )
            ]
            for p in (old, page, edited, other, current, fixture):
                p.touch()
            retain(root, "preview", [old, page, edited, fixture])
            edited.write_bytes(b"modified")
            retain(root, "preview", [current])
            self.assertFalse(old.exists() or page.exists())
            self.assertTrue(all(p.exists() for p in (other, current, edited, fixture)))
