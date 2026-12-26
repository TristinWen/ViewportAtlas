import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from atlas_transaction import Frames


class FirstPublish(unittest.TestCase):
    def test_rollback_new_folders_and_merge_existing(self):
        with tempfile.TemporaryDirectory() as base:
            root = Path(base).resolve()
            tx = Frames(root)
            self.addCleanup(tx.close)
            fresh = root / "first" / "500x200"
            old = root / "second" / "800x600"
            old.mkdir(parents=True)
            (old / "kept.txt").write_text("original")
            for f in [fresh, old]:
                (tx.stage(f) / "offline.json").write_text("new")
            with patch("atlas_transaction.save", side_effect=OSError("publish failed")):
                with self.assertRaises(OSError):
                    tx.publish([])
            self.assertFalse(fresh.exists())
            self.assertEqual((tx.changed[fresh] / "offline.json").read_text(), "new")
            self.assertFalse((old / "offline.json").exists())
            self.assertEqual((old / "kept.txt").read_text(), "original")
