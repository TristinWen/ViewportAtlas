import json, unittest, tempfile
from pathlib import Path
from types import SimpleNamespace
from atlas_focus import costs, packed_page, encode


class TokenEnvelope(unittest.TestCase):
    def test_shared_values(self):
        original = [{"id": str(i), "path": "兄弟节点" * 40} for i in range(20)]
        args = SimpleNamespace(limit=20, offset=2, budget=920)
        page = packed_page(dict(items=original), args)
        self.assertLessEqual(len(encode(page).encode()), 920)
        for i, row in enumerate(page["items"], 2):
            self.assertEqual(
                page["dictionary"][row["path"]["$ref"]], original[i]["path"]
            )
        self.assertEqual(page["remaining"] + len(page["items"]), 18)
        self.assertGreater(len(page["items"]), 1)

    def test_unknown_images_are_not_free(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            events = root / "events.jsonl"
            data = [
                dict(kind=kind, tokens=7)
                for kind in ("prompt", "response", "toolInput", "toolOutput", "skill")
            ]
            data.append(dict(kind="image", width=800, height=600))
            for known in (False, True):
                if known:
                    data[-1]["tokens"] = 23
                events.write_text("\n".join(map(json.dumps, data)))
                result = costs(root, events)
                self.assertEqual(result["session"]["imagePixels"], 480000)
                self.assertEqual(result["session"]["turns"], 1)
                self.assertEqual(result["toolInputs"], 7)
                self.assertEqual(
                    result["session"]["totalTokens"], 58 if known else None
                )
