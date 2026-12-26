from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from duo import ProjectContext, PROJECTS
from settings import read_profile
from unity_capture import source, wait_editor


class CaptureContextTests(unittest.TestCase):
    def test_same_name_concurrent_contexts_do_not_read_the_guide(self):
        with TemporaryDirectory() as tmp:
            contexts = []
            before = PROJECTS.copy()
            for width in (100, 200):
                root = Path(tmp) / str(width) / "demo"
                root.mkdir(parents=True)
                cfg = root / "chosen.json"
                cfg.write_text(
                    json.dumps(
                        dict(
                            profile="A",
                            reference=[width, 300],
                            guide="README.md",
                            profiles={"A": [["Sample", width, 300, "portrait"]]},
                        )
                    )
                )
                profile = read_profile(file=cfg, include_guide=False)
                contexts.append(ProjectContext.from_projects({"demo": root}, profile))

            def render(ctx):
                row = dict(
                    adapter="ugui",
                    prefab="Assets/Card.prefab",
                    options={"fillRoot": True},
                )
                return source(row, Path(tmp), context=ctx)

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(render, contexts))
            self.assertIn("Vector2Int(100,300)", results[0])
            self.assertIn("Vector2Int(200,300)", results[1])
            self.assertEqual(PROJECTS.copy(), before)
            with patch(
                "unity_capture.call",
                return_value=dict(ProjectPath=str(root), Ready=True, IsPlaying=False),
            ):
                self.assertEqual(
                    wait_editor("demo", context=contexts[0]), "Editor project mismatch"
                )
                self.assertEqual(wait_editor("demo", context=contexts[1]), "")
