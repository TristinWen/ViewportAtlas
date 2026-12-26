import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from atlas_scenarios import binding_review, expand_suite, store_recipe


def suite():
    sub = dict(
        mount="List",
        prefab="Assets/Item.prefab",
        each="${item.items}",
        key="${item.id}",
        nodes={"Title": "${parent.id}.${index}.${key}"},
    )
    group = dict(
        mount="Panel",
        prefab="Assets/Row.prefab",
        each="${model.items}",
        key="${item.id}",
        poolSize=2,
        sortBy="id",
        children=[sub],
    )
    recipe = dict(
        data=dict(
            composition=[group],
            nodes={
                "Caption": {"$locale": "welcome"},
                "Amount": {"$format": "money", "value": 1234.56},
                "Date": {"$format": "datetime", "value": "${now}", "offsetMinutes": 60},
                "Avatar": {"$choose": ["one", "two", "three"]},
            },
        ),
        states={"failed": {"nodes": {"Alert": {"active": True}}}},
        keyframes={"open": {"nodes": {"Card": {"active": True}}}},
    )
    model = dict(
        items=[dict(id=i, items=[dict(id=0), dict(id=1)]) for i in range(5, 0, -1)]
    )
    case = dict(
        id="list",
        host="Assets/UI.prefab",
        model=model,
        recipe=recipe,
        matrix=dict(
            states=["failed"],
            locales=["de"],
            counts=["empty", "one", "page", "overflow", "max"],
            pageSize=2,
            positions=["first", "middle", "last"],
        ),
        keyframe="open",
    )
    return dict(
        cases=[case], translations={"en": {"welcome": "Welcome 99"}}, now=0, seed=17
    )


class ScenarioTests(unittest.TestCase):
    def test_nested_pool_and_states(self):
        config = suite()
        result = expand_suite(config)
        self.assertEqual(result, expand_suite(config))
        self.assertEqual(len(result["cases"]), 15)
        self.assertFalse(result["cases"][0]["data"]["composition"])
        last = result["cases"][-1]
        self.assertEqual(last["scenario"]["lists"][0]["indices"], [3, 4])
        self.assertEqual(last["scenario"]["translations"], {"welcome": "en"})
        rows = last["data"]["composition"]
        self.assertEqual([r["key"] for r in rows], [4, 5])
        self.assertEqual(rows[0]["children"][1]["nodes"]["Title"], "4.1.1")
        text = last["data"]["nodes"]
        self.assertEqual(text["Amount"], "1.234,56")
        self.assertEqual(text["Date"], "1970-01-01 01:00:00")
        self.assertTrue(text["Alert"]["active"])
        self.assertTrue(text["Card"]["active"])

    def test_bad_keys_and_missing_values(self):
        config = suite()
        case = config["cases"][0]
        case["model"]["items"][0]["id"] = 1
        with self.assertRaisesRegex(ValueError, "Duplicate item key"):
            expand_suite(config)
        case["recipe"]["data"]["composition"][0]["each"] = "${model.unknown}"
        with self.assertRaisesRegex(ValueError, "Unbound"):
            expand_suite(config)

    def test_snapshot_and_fallback(self):
        config = suite()
        config["cases"][0].update(
            keyframe="unknown",
            pseudo="digits",
            snapshot={"nodes": {"Missing": {"$locale": "absent"}}},
            sceneStack=[dict(mount="Overlay", prefab="Assets/Dialog.prefab")],
        )
        case = expand_suite(config)["cases"][0]
        self.assertEqual(case["data"]["nodes"]["Caption"], "Welcome 99000")
        self.assertEqual(case["scenario"]["sceneStack"], ["Overlay"])
        self.assertEqual(len(case["scenario"]["warnings"]), 2)

    def test_private_review_invalidates_only_dependencies(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.dict(os.environ, VIEWPORTATLAS_HOME=str(Path(d) / "home")),
        ):
            root = Path(d) / "project"
            code = root / "Assets/Row.cs"
            code.parent.mkdir(parents=True)
            code.write_text("row.SetActive(true);")
            rel = "Assets/Row.cs"
            self.assertEqual(binding_review(root, [rel])[rel]["lines"], [1])
            store_recipe(
                root,
                "dashboard",
                dict(data={"nodes": {"Title": "ok"}}, dependencies=[rel]),
            )
            cfg = dict(cases=[dict(id="host", recipe="dashboard")])
            self.assertEqual(expand_suite(cfg, root)["cases"][0]["dependencies"], [rel])
            code.write_text("row.SetActive(false);")
            with self.assertRaisesRegex(ValueError, "Stale binding recipe"):
                expand_suite(cfg, root)

    def test_binding_draft_is_restricted_and_honors_review_hashes(self):
        from atlas_scenarios import binding_draft

        with (
            tempfile.TemporaryDirectory() as temp,
            patch.dict(os.environ, VIEWPORTATLAS_HOME=str(Path(temp) / "store")),
        ):
            root = Path(temp) / "project"
            source = "Assets/Card.cs"
            path = root / source
            path.parent.mkdir(parents=True)
            path.write_text(
                "name.text = row.title;\nicon.gameObject.SetActive(row.shown);\nother.SetText(Convert(row));"
            )
            draft = binding_draft(
                root, [source], dict(name="Name", icon="Logo"), model="row"
            )
            self.assertEqual(
                draft["recipe"]["data"]["nodes"],
                {
                    "Name": {"text": "${model.title}"},
                    "Logo": {"active": "${model.shown}"},
                },
            )
            self.assertEqual(draft["review"], [dict(source=source, line=3)])
            path.write_text("name.text = row.title;\nname.text = row.other;")
            with self.assertRaisesRegex(ValueError, "changed after binding review"):
                store_recipe(root, "card", draft["recipe"])
            self.assertFalse(
                binding_draft(root, [source], dict(name="Title"), "row")["recipe"][
                    "data"
                ]["nodes"]
            )
