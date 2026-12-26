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
