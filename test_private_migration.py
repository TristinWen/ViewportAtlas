import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from atlas_migrate import run
from atlas_scenarios import expand_suite
from project_rules import save
from test_offline import CARD


class MigrationTests(unittest.TestCase):
    def test_review_apply_and_cross_host_rejection(self):
        with (
            TemporaryDirectory() as tmp,
            patch.dict(os.environ, VIEWPORTATLAS_HOME=str(Path(tmp) / "private")),
        ):
            root = Path(tmp) / "project"
            path = root / "Assets/Card.prefab"
            path.parent.mkdir(parents=True)
            path.write_text(CARD)
            args = SimpleNamespace(
                source=Path(tmp) / "legacy.json", case="card", name="scene", apply=False
            )
            case = dict(id="card", host="Assets/Card.prefab")
            config = dict(cases=[case], sizes=["100x60"])
            save(
                args.source,
                dict(
                    overrides={
                        case["host"]: dict(activate=["Card"], script="not allowed")
                    }
                ),
            )
            self.assertFalse(run(args, root, config)["compatible"])
            args.apply = True
            with self.assertRaisesRegex(ValueError, "incompatible"):
                run(args, root, config)
            save(args.source, dict(overrides={case["host"]: dict(activate=["Card"])}))
            self.assertTrue(run(args, root, config)["applied"])
            case["recipe"] = "scene"
            self.assertTrue(
                expand_suite(config, root)["cases"][0]["data"]["nodes"]["Card"][
                    "active"
                ]
            )
            case["host"] = "Assets/Other.prefab"
            with self.assertRaisesRegex(ValueError, "another host"):
                expand_suite(config, root)
            self.assertEqual(path.read_text(), CARD)
