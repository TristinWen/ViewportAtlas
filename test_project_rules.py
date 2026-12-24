import unittest, tempfile, os
from pathlib import Path
from unittest.mock import patch
from project_rules import ProjectRules


class Rules(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        env = patch.dict(os.environ, VIEWPORTATLAS_HOME=str(self.root / "cache"))
        env.start()
        self.addCleanup(env.stop)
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

    def test_render(self):
        from offline_ui import Preview
        from test_offline import CARD

        f = self.root / "Assets/Card.prefab"
        f.write_text(
            CARD
            + "--- !u!114 &6\nMonoBehaviour:\n  m_GameObject: {fileID: 1}\n  m_Script: {guid: "
            + self.guid
            + "}\n  ratio: 0.5\n"
        )
        self.store.register(
            [
                dict(
                    source="Assets/Test.cs",
                    steps=[
                        dict(
                            phase="after",
                            when=[">", "screen.w", "screen.h"],
                            set=dict(
                                scale=[
                                    "component.ratio",
                                    ["/", "size.h", "parent.h"],
                                    1,
                                ]
                            ),
                        )
                    ],
                )
            ]
        )
        view = Preview(self.root, f)
        self.assertEqual(view.draw(100, 40)[2][0]["rect"][3], 10)
        self.assertEqual(view.draw(40, 100)[2][0]["rect"][3], 20)

    def test_array(self):
        from layout_rules import apply

        data = dict(records=[dict(mask=0), dict(mask=2, x=50)])
        steps = [
            dict(
                each="records",
                when=["&", "item.mask", 2],
                set=dict(anchoredPosition=["item.x", 3]),
            )
        ]
        rect = apply([(data, dict(steps=steps))], {}, (20, 10), (0, 0, 20, 10), 1)
        self.assertEqual(rect["m_AnchoredPosition"]["x"], 50)

    def test_review_is_scoped(self):
        from offline_ui import Preview
        from test_offline import CARD
        from viewportatlas import compact_results

        self.store.scan()
        path = self.root / "Assets/Card.prefab"
        path.write_text(
            CARD
            + "--- !u!114 &6\nMonoBehaviour:\n  m_GameObject: {fileID: 1}\n  m_Script: {guid: "
            + self.guid
            + "}\n"
        )
        warnings = Preview(self.root, path).draw(60, 60)[1]
        summary = compact_results([dict(warnings=warnings)], "report")
        self.assertEqual(summary["firstCandidates"], ["Assets/Test.cs"])

    def test_first_open_and_dependency(self):
        from offline_assets import AssetIndex

        (self.root / "ProjectSettings").mkdir()
        (self.root / "ProjectSettings/ProjectVersion.txt").touch()
        self.assertIn(self.guid, AssetIndex(self.root).rules.candidates)
        with patch.object(ProjectRules, "scan", side_effect=AssertionError):
            AssetIndex(self.root)
        dep = self.src.with_name("Config.cs")
        dep.write_text("v1")
        self.store.register(
            [
                dict(
                    source="Assets/Test.cs",
                    dependencies=["Assets/Config.cs"],
                    steps=[dict(set=dict(pivot=[0, 1]))],
                )
            ]
        )
        dep.write_text("v2")
        with self.assertRaisesRegex(ValueError, "Stale"):
            ProjectRules(self.root).lookup(self.guid)
        self.store.forget(self.guid)
        self.assertIsNone(ProjectRules(self.root).lookup(self.guid))
