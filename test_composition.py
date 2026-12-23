from pathlib import Path
import unittest, tempfile
from offline_ui import Preview
from test_offline import CARD


class CompositionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        p = self.root / "Assets/Card.prefab"
        p.parent.mkdir()
        p.write_text(CARD)
        self.v = Preview(self.root, p)
        self.spec = dict(mount="Card", prefab="Assets/Card.prefab")

    def test_root_text_shorthand(self):
        obj = self.v.locate("Card")
        self.v.texts[obj] = {}
        for value in ("text", 42, ""):
            self.v.configure(dict(nodes={"Card": value}))
            self.assertEqual(self.v.texts[obj]["m_text"], str(value))

    def test_nested_isolated(self):
        rule = dict(path="Card", sizeDelta=[16, 18], when=dict(orientation="landscape"))
        self.v.configure(
            dict(
                composition=[
                    dict(self.spec, children=[dict(self.spec, overrides=[rule])]),
                    self.spec,
                ]
            )
        )
        for w, h, width in [(100, 80, 16), (80, 100, 10)]:
            _, _, nodes = self.v.draw(w, h)
            self.assertEqual(len(nodes), 4)
            self.assertEqual(nodes[2]["path"], "Card/[mount:0]/Card/[mount:0]/Card")
            self.assertEqual(nodes[2]["rect"][2], width)
            self.assertEqual(nodes[3]["rect"][2], 10)

    def test_invalid(self):
        for spec in [
            dict(self.spec, prefab="../bad.prefab"),
            dict(self.spec, mount="missing"),
            dict(self.spec, children=1),
        ]:
            with self.assertRaises(ValueError):
                self.v.configure(dict(composition=[spec]))

    def test_bottom_up(self):
        layout = {"Card": {"axis": "vertical", "spacing": 2}}
        row = dict(
            self.spec,
            layouts=layout,
            fitHeight={"from": "Card"},
            children=[self.spec, self.spec],
        )
        self.v.configure(dict(layouts=layout, composition=[row, self.spec]))
        _, _, nodes = self.v.draw(80, 100)
        self.assertEqual([n["rect"][3] for n in nodes], [64, 42, 20, 20, 20])
        self.assertEqual(nodes[-1]["rect"][1] - nodes[1]["rect"][1], 44)

    def test_summary(self):
        from viewportatlas import compact_results

        rows = [
            dict(nodes=[{}], warnings=[f"item{i}: missing texture"]) for i in range(40)
        ]
        result = compact_results(rows, "report.json")
        self.assertEqual(
            result["warnings"], [dict(count=40, example="item0: missing texture")]
        )
        self.assertEqual(result["nodes"], 40)
