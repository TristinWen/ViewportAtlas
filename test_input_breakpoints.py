from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import unittest

from atlas_experiments import _brackets, _breakpoint, _input_probe, changed
from project_rules import save


class InputReductionTests(unittest.TestCase):
    def test_segments_and_endpoints(self):
        result = _brackets(lambda n: 20 <= n < 45 or n >= 72, 0, 100, 11)
        self.assertEqual(
            result["brackets"],
            [
                dict(passed=19, failed=20),
                dict(passed=45, failed=44),
                dict(passed=71, failed=72),
            ],
        )
        self.assertTrue(result["nonMonotonic"])
        self.assertEqual(result["failure"], 20)
        self.assertIsNone(_brackets(lambda n: False, 0, 0, 3)["failure"])
        self.assertIsNone(_brackets(lambda n: True, 0, 8, 4)["previousPass"])

    def test_nested_text_and_list_keep_unrelated_fields(self):
        row = dict(mount="List", nodes={"Name": {"fontSize": 13, "text": "玩家Ana"}})
        data = dict(composition=[row, dict(mount="Overlay"), row])
        before = deepcopy(data)
        bounds, patch = _input_probe(data, dict(axis="text", path="Name", scope=[0]))
        self.assertEqual(bounds, [0, 5])
        self.assertEqual(
            changed(data, patch(2)["data"])["composition"][0]["nodes"]["Name"],
            dict(fontSize=13, text="玩家"),
        )
        bounds, patch = _input_probe(data, dict(axis="items", mount="List"))
        self.assertEqual(bounds, [0, 2])
        self.assertEqual(patch(0)["data"]["composition"], [dict(mount="Overlay")])
        self.assertEqual(data, before)

    def test_repeater_supports_empty_without_losing_layout(self):
        data = dict(
            repeaters=[
                dict(container="Host", items=[{}, {}], layout={"axis": "vertical"})
            ]
        )
        bounds, patch = _input_probe(data, dict(axis="items", mount="Host"))
        self.assertEqual(
            patch(0)["data"], dict(repeaters=[], layouts={"Host": {"axis": "vertical"}})
        )
        self.assertEqual(len(patch(1)["data"]["repeaters"][0]["items"]), 1)
        with self.assertRaisesRegex(ValueError, "exceeds fixture"):
            _input_probe(data, dict(axis="items", mount="Host", range=[0, 3]))

    def test_preserves_legacy_width_and_replayable_text_witnesses(self):
        base = dict(
            sizes=["100x80"], cases=[dict(data=dict(nodes={"Name": "abcdefghij"}))]
        )
        args = SimpleNamespace(
            width=[1, 10], height=80, samples=4, match="Name", kind="bounds"
        )
        trace = []

        def probe(name, changes, sizes):
            trace.append(dict(unknown=False, input=changes))
            return {1: dict(kind="bounds", path="Name")} if int(name) >= 6 else {}

        self.assertEqual(_breakpoint(base, args, probe, trace)["failure"], [6, 80])
        with TemporaryDirectory() as folder:
            trace.clear()
            args.width = args.height = None
            args.options = Path(folder) / "options.json"
            save(args.options, dict(axis="text", path="Name"))
            result = _breakpoint(base, args, probe, trace)
            self.assertEqual((result["previousPass"], result["failure"]), (5, 6))
            self.assertEqual(
                sorted(
                    row["input"]["data"]["nodes"]["Name"]
                    for row in trace
                    if "input" in row
                ),
                ["abcde", "abcdef"],
            )
