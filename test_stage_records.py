from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from atlas_stages import NodeStages, inspect_stages
from offline_ui import Preview
from project_rules import save
from test_compositing import PARENT, CHILD


class NodeStageTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        host = self.root / "Assets/Card.prefab"
        host.parent.mkdir()
        host.write_text(PARENT + CHILD)
        self.view = Preview(self.root, host)

    def test_immutable_stages_and_rect_deltas(self):
        self.view.configure(
            {"overrides": [dict(path="Icon", sizeDelta=[16, 20], scale=[2, 1, 1])]}
        )
        _, _, nodes = self.view.draw(100, 60, geometry_only=True, trace=True)
        stages = NodeStages.collect(nodes[1], [dict(kind="test")])
        self.assertEqual(stages.source["rect"][2], 10)
        self.assertEqual(stages.bound["rect"][2], 16)
        self.assertEqual(stages.layout["causes"]["transformDelta"][2], 16)
        self.assertEqual(stages.layout["rect"][2], 32)
        with self.assertRaises(TypeError):
            stages.evidence["issues"][0]["kind"] = "changed"
        nodes[1]["rect"][2] = 1
        self.assertEqual(stages.export()["layout"]["rect"][2], 32)

    def test_trace_records_link_matching_evidence_only(self):
        nodes = self.view.draw(100, 60, geometry_only=True, trace=True)[2]
        save(self.root / "card/100x60/offline.json", dict(nodes=nodes))
        save(self.root / "review-run.json", {"runId": "one"})
        save(
            self.root / "issues.json",
            [
                dict(
                    case="card",
                    size="100x60",
                    path="Card/Icon",
                    fileID=11,
                    kind="bounds",
                )
            ],
        )
        args = SimpleNamespace(
            case="card",
            size="100x60",
            fields=None,
            budget=None,
            limit=2,
            offset=0,
            match="Icon",
        )

        def evidence(run):
            result = inspect_stages(self.root, args, dict(runId=run), self.root)
            return result["nodes"][0]["stages"]["evidence"]

        self.assertEqual(evidence("one")["issues"][0]["kind"], "bounds")
        self.assertEqual(evidence("two")["status"], "unverified")

    def test_rect_cycle_includes_parent_chain(self):
        self.view.rects[12]["m_Children"] = [dict(fileID=2)]
        with self.assertRaisesRegex(ValueError, "Card -> Card/Icon/Card .*cyclic"):
            self.view.draw(100, 60, geometry_only=True)
