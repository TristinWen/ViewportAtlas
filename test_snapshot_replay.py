from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import os
import unittest

from atlas_scenarios import expand_suite
from atlas_snapshot import run, sanitize
from project_rules import save
from test_offline import CARD


class SnapshotTests(unittest.TestCase):
    def test_dry_run_replay_and_failed_replacement_leave_project_untouched(self):
        with (
            TemporaryDirectory() as temp,
            patch.dict(os.environ, VIEWPORTATLAS_HOME=str(Path(temp) / "private")),
        ):
            root = Path(temp) / "project"
            host = root / "Assets/Card.prefab"
            host.parent.mkdir(parents=True)
            host.write_text(CARD)
            args = SimpleNamespace(
                name="open",
                case="ui",
                source=Path(temp) / "raw.json",
                map=Path(temp) / "map.json",
                apply=False,
            )
            save(
                args.source,
                dict(
                    properties=[
                        dict(
                            path="secret_name",
                            text="DO NOT LOG",
                            anchoredPosition=[10, 4],
                        )
                    ]
                ),
            )
            save(
                args.map,
                {"secret_name": dict(target="Card", fields=["anchoredPosition"])},
            )
            config = dict(
                cases=[dict(id="ui", host="Assets/Card.prefab")], sizes=["100x60"]
            )
            self.assertFalse(run(args, root, config)["stored"])
            args.apply = True
            self.assertTrue(run(args, root, config)["stored"])
            save(args.map, {"secret_name": dict(target="Card", fields=["text"])})
            with self.assertRaisesRegex(ValueError, "allowlist"):
                run(args, root, config)
            config["cases"][0]["runtimeSnapshot"] = "open"
            data = expand_suite(config, root)["cases"][0]["data"]
            self.assertEqual(data["overrides"][0]["anchoredPosition"], [10, 4])
            private = next((Path(temp) / "private").rglob("snapshots/*.json"))
            self.assertNotIn("secret_name", private.read_text())
            self.assertNotIn("DO NOT LOG", private.read_text())
            self.assertEqual(host.read_text(), CARD)

    def test_redacted_text_uses_only_declared_length(self):
        data, count = sanitize(
            [dict(path="A", textLength=3, text="raw")],
            {"A": dict(target="Title", fields=["textLength"])},
        )
        self.assertEqual(data["nodes"]["Title"]["text"], "xxx")
        self.assertEqual(count, 1)

    def test_encoded_editor_properties(self):
        from base64 import b64encode

        path = "Panel/Label"
        sample = dict(path=b64encode(path.encode()).decode(), active=True)
        selection = {path: dict(target="Caption", fields=["active"])}
        data, _ = sanitize([sample], selection, "base64")
        self.assertTrue(data["nodes"]["Caption"]["active"])
        with self.assertRaisesRegex(ValueError, "encoded"):
            sanitize([dict(path="%!@")], selection, "base64")
