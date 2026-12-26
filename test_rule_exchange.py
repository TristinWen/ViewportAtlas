import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import os
from project_rules import ProjectRules

from layout_rules import apply, number


class RuleTraceTests(unittest.TestCase):
    def test_versioned_events_and_conflicts(self):
        log = []
        rule = dict(
            source="Assets/S.cs",
            steps=[
                dict(when=["<", "screen.w", 200], set=dict(pivot=[0, 0])),
                dict(
                    let=dict(m=["/", "screen.w", 200]),
                    set=dict(pivot=["variables.m", 0]),
                ),
                dict(when=0, set=dict(pivot=[1, 1])),
            ],
        )
        rect = apply([({}, rule)], {}, (100, 200), (0, 0, 100, 200), 1, trace=log)
        self.assertEqual(rect["m_Pivot"]["x"], 0.5)
        self.assertEqual(log[1]["conflicts"], ["m_Pivot"])
        self.assertFalse(log[2]["matched"])

    def test_arithmetic_and_nesting_guard(self):
        expr = 0
        for _ in range(42):
            expr = ["+", 1, expr]
        for item in (expr, ["/", 1, 0], ["exec", 1, 1]):
            with self.assertRaises(ValueError):
                number(item, {})


class ScopedRules(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "project"
        self.assets = self.root / "Assets"
        self.assets.mkdir(parents=True)
        env = patch.dict(os.environ, VIEWPORTATLAS_HOME=str(Path(tmp.name) / "store"))
        env.start()
        self.addCleanup(env.stop)
        for i in (1, 2):
            (self.assets / f"Script{i}.cs").write_text("RectTransform rect;")
            (self.assets / f"Script{i}.cs.meta").write_text("guid: " + str(i) * 32)
        self.store = ProjectRules(self.root)
        self.spec = dict(
            source="Assets/Script1.cs",
            dependencies=["Assets/Script2.cs"],
            steps=[{"set": {"pivot": [1, 0]}}],
        )

    def test_changed_scope_and_dependency(self):
        from test_offline import CARD

        (self.assets / "Card.prefab").write_text(
            CARD.replace("fe87c0e1cc204ed48ad3b37840f39efc", "1" * 32)
        )
        hosts = ["Assets/Card.prefab"]
        self.assertEqual(self.store.scan(hosts)["changed"], 1)
        self.assertEqual(self.store.scan(hosts)["changed"], 0)
        self.store.register([self.spec])
        (self.assets / "Script2.cs").write_text("RectTransform changed;")
        scoped = self.store.scan(hosts)
        self.assertEqual(scoped["stale"], ["Assets/Script1.cs"])
        self.assertEqual(
            scoped["dependencies"], {"Assets/Script1.cs": ["Assets/Script2.cs"]}
        )

    def test_export_import_and_rollback(self):
        self.store.register([dict(self.spec, note="C:/private/name")])
        bundle = self.store.export()
        self.assertNotIn("private", str(bundle))
        self.store.forget("1" * 32)
        self.assertEqual(self.store.import_rules(bundle)["added"], ["1" * 32])
        self.assertFalse(self.store.rules)
        self.store.import_rules(bundle, preview=False)
        self.assertTrue(self.store.lookup("1" * 32))
        self.assertEqual(self.store.rollback()["restored"], 0)
        self.assertFalse(self.store.rules)
        bundle["rules"]["1" * 32]["source"] = "../private.cs"
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.store.import_rules(bundle, preview=False)
        bundle["sha256"] = self.store._checksum(bundle["rules"])
        with self.assertRaisesRegex(ValueError, "private"):
            self.store.import_rules(bundle, preview=False)

    def test_export_rejects_stale_dependencies(self):
        self.store.register([self.spec])
        bundle = self.store.export()
        (self.assets / "Script2.cs").write_text("changed")
        with self.assertRaisesRegex(ValueError, "Stale"):
            self.store.import_rules(bundle)
        with self.assertRaisesRegex(ValueError, "Stale"):
            self.store.export()
