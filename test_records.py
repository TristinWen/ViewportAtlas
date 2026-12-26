import tempfile, unittest, os
from unittest.mock import patch
from pathlib import Path
from atlas_records import Records


class RecordTests(unittest.TestCase):
    def test_metadata_reuse_and_corruption_fallback(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, VIEWPORTATLAS_STRICT_CACHE="0"),
        ):
            path = Path(folder)
            index = Records(path, "test", 33)
            file = path / "check.json"
            index.write(file, dict(count=2))
            index.flush()
            cached = Records(path, "test", 33)
            self.assertEqual(cached.read(file), {"count": 2})
            self.assertEqual(cached.hits, 1)
            file.write_bytes(b'{"count":304}')
            self.assertEqual(cached.read(file), {"count": 304})
            cached.path.write_bytes(b"broken")
            self.assertEqual(Records(path, "test", 33).read(file), {"count": 304})
            os.environ["VIEWPORTATLAS_STRICT_CACHE"] = "1"
            self.assertFalse(Records(path, "test", 33).enabled)
