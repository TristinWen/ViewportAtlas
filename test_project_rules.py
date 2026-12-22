import unittest, tempfile, os
from pathlib import Path
from unittest.mock import patch
from project_rules import ProjectRules


class Rules(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(
            patch.dict(os.environ, VIEWPORTATLAS_HOME=str(self.root / "cache"))
        )
        self.src = self.root / "Assets/Test.cs"
        self.src.parent.mkdir()
        self.src.write_text("RectTransform rect;")
        self.guid = "a" * 32
        self.src.with_suffix(".cs.meta").write_text("guid: " + self.guid)
        self.store = ProjectRules(self.root)

    def test_scan_pin_invalidate(self):
        self.assertEqual(self.store.scan()["changed"], 1)
        self.assertEqual(self.store.scan()["changed"], 0)
        self.store.register(
            [dict(source="Assets/Test.cs", steps=[{"set": {"pivot": [0, 1]}}])]
        )
        self.assertTrue(ProjectRules(self.root).lookup(self.guid))
        self.assertFalse(ProjectRules(self.root / "other").rules)
        self.src.write_text("RectTransform other;")
        with self.assertRaisesRegex(ValueError, "Stale"):
            ProjectRules(self.root).lookup(self.guid)
