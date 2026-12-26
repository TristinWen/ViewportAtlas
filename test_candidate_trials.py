from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from unittest.mock import patch
import os
import unittest

from atlas_experiments import _trial_patches, _assess, experiment
from project_rules import save


class TrialCandidates(unittest.TestCase):
    def test_independent_candidates_and_legacy_patch(self):
        candidates = _trial_patches(
            dict(
                candidates=[
                    dict(
                        path="Label",
                        field="fontSize",
                        values=[12, 14],
                        when={"minWidth": 200},
                    )
                ]
            )
        )
        self.assertEqual(len(candidates), 2)
        self.assertEqual(
            candidates["1.fontSize.2"]["data"]["overrides"],
            [dict(path="Label", fontSize=14, when={"minWidth": 200})],
        )
        self.assertEqual(_trial_patches(candidates), candidates)
        for field, values in (
            ("active", [False]),
            ("fontSize", [10] * 25),
            ("scale", [[0, 0, 1]]),
        ):
            with self.assertRaises(ValueError):
                _trial_patches(
                    dict(candidates=[dict(path="Name", field=field, values=values)])
                )

    def test_new_worse_hidden_and_unknown_never_qualify(self):
        initial = {"a": {}, "b": dict(pixels=1)}
        for found, lost, unknown in [
            ({"c": {}}, set(), 0),
            ({"b": dict(pixels=3)}, set(), 0),
            ({}, {"title"}, 0),
            ({}, set(), 1),
        ]:
            _, score = _assess(initial, found, lost, unknown)
            self.assertFalse(score["eligible"])

    def test_real_orbit_trial_is_replayable(self):
        root = Path(__file__).resolve().parent / "examples/orbit"
        host = root / "Assets/Orbit.prefab"
        original = host.read_bytes()
        with (
            TemporaryDirectory() as folder,
            patch.dict(os.environ, VIEWPORTATLAS_HOME=str(Path(folder) / "cache")),
        ):
            out = Path(folder)
            manifest = out / "suite.json"
            case = dict(
                id="orbit",
                host="Assets/Orbit.prefab",
                data=dict(overrides=[dict(path="Launch", anchoredPosition=[180, 60])]),
            )
            save(manifest, dict(cases=[case], sizes=["480x800"], reference="480x800"))
            args = SimpleNamespace(
                case="orbit",
                command="trial",
                geometry_only=True,
                options=out / "options.json",
            )
            save(
                args.options,
                dict(
                    candidates=[
                        dict(
                            path="Launch",
                            field="anchoredPosition",
                            values=[[180, 60], [-30, 60]],
                        )
                    ]
                ),
            )
            result = experiment(root, manifest, out, {}, args)
            self.assertEqual(result["recommended"], "1.anchoredPosition.2")
            save(args.options, result["replay"])
            replay = experiment(root, manifest, out, {}, args)
            self.assertEqual(result["recommended"], replay["recommended"])
            self.assertEqual(host.read_bytes(), original)
