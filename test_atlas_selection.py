from pathlib import Path
from unittest.mock import patch
import os
from tempfile import TemporaryDirectory
from unittest import TestCase

from atlas_experiments import impact
from atlas_inputs import load_manifest
from atlas_suite import execute, read
from atlas_checks import review
from project_rules import save


class ImpactTests(TestCase):
    def test_single_size_data_change_and_shared_asset(self):
        from shutil import copytree

        with TemporaryDirectory() as directory, patch.dict(os.environ,VIEWPORTATLAS_HOME=directory):
            home = Path(directory).resolve()
            root = home / "project"
            copytree(Path(__file__).resolve().parent/"examples/orbit", root)
            manifest = root/"suite.json"
            out = home/"out"
            data = read(manifest)
            data["cases"][0]["data"] = "labels.json"
            save(manifest,data)
            save(root/"labels.json",{})
            execute(root,manifest,out,"offline")
            review(out,{},True)
            original = (out/"suite.json").read_bytes()
            save(root/"labels.json",dict(overrides=[dict(path="Orbit/Mark",when={"width":480},
                                                       scale=[.9,.9,1])]))
            config = load_manifest(manifest,root)
            result = impact(root,config,out,["labels.json"],manifest=manifest,verify=True)
            self.assertEqual((result["sample"],result["verified"]),(["orbit/480x800"],1))
            self.assertEqual((out/"suite.json").read_bytes(),original)
            self.assertEqual(impact(root,config,out,["Assets/Aster.png"])["affected"],2)
            self.assertTrue(impact(root,config,out,["Unknown.cs"])["fallback"])
            self.assertEqual(impact(root,config,out,[],all_frames=True)["affected"],2)

    def test_selection_rotation_full_and_explicit_capture(self):
        from atlas_experiments import plan_samples
        with TemporaryDirectory() as directory:
            out = Path(directory)
            rows = [dict(case=f"c{i}",width=100,height=100,projectId="p") for i in range(5)]
            save(out/"suite.json",rows)
            save(out/"issues.json",[dict(case="c3",size="100x100",priority="high",kind="bounds")])
            first = plan_samples(out,2)
            self.assertEqual(first["recommended"][0]["frame"],"c3/100x100")
            self.assertIn("random-control",first["recommended"][1]["reasons"])
            self.assertFalse(read(out/"sampling.json")["measured"])
            second = plan_samples(out,2,calibrate_every=2)
            self.assertEqual(second["selected"],5)
            with (patch("atlas_inputs.freshness",return_value={"stale":False}),
                  patch("atlas_inputs.load_manifest",return_value={}),
                  patch("atlas_selection.run_selected",return_value=dict(
                     rows=[dict(row,mae=1) for row in rows],reports=[])) as runner):
                result = plan_samples(out,1,all_frames=True,capture=True)
                self.assertEqual(result["captured"],5)
                runner.assert_called_once()
            self.assertEqual(len(read(out/"sampling.json")["measured"]),5)
