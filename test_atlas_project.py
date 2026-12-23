import unittest, tempfile
from pathlib import Path
from argparse import Namespace
from atlas_project import run, save


class ProjectTest(unittest.TestCase):
    def test_config(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            (p / "Assets/UI").mkdir(parents=True)
            (p / "Assets/UI/a.prefab").touch()
            a = Namespace(
                config=p / "local.json",
                command="init",
                root=p,
                output=p / "out",
                manifest=p / "m.json",
                match="/ui/",
            )
            save(
                a.manifest,
                dict(
                    sizes=["30x40", "40x30"],
                    cases=[dict(id="a", host="Assets/UI/a.prefab")],
                ),
            )
            self.assertEqual(run(a)["frames"], 2)
            with self.assertRaises(ValueError):
                run(a)
            a.command = "scan"
            self.assertEqual(run(a)["count"], 1)
            a.command = "doctor"
            self.assertEqual(run(a)["cases"], 1)
