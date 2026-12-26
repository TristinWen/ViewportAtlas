from datetime import date
from unittest import TestCase

from atlas_checks import detect
from atlas_constraints import Neighbors, causes, waiver


def node(path, x=0, y=0, **fields):
    return dict(path=path, fileID=path, graphic="image", rect=[x, y, 40, 40], **fields)


def find(nodes, **options):
    return detect(dict(nodes=nodes, warnings=[]), 300, 300, options)


class Constraints(TestCase):
    def test_cut_edges_and_ancestry(self):
        tree = [
            node("root", 10),
            node("root/a", 0, interactive=True),
            node("root/a/b", -10, interactive=True),
        ]
        a, b = find(tree, checkParent=True)
        self.assertEqual(
            (a["kind"], a["sides"], a["visibleRatio"]),
            ("parent-overflow", {"left": 10}, 0.75),
        )
        self.assertEqual((b["kind"], b["source"]), ("bounds", "screen"))
        causes([a, b])
        self.assertEqual(b["firstAffectedAncestor"], a["path"])
        self.assertEqual(a["affectedDescendants"], 1)

    def test_event_and_opacity(self):
        label = dict(node("label", drawOrder=1), graphic="text")
        cover = node("cover", drawOrder=2, raycast=True, alphaCoverage=0.02)
        self.assertEqual(find([label, cover]), [])
        cover["alphaCoverage"] = 1
        self.assertEqual(find([label, cover])[0]["kind"], "text-obscured")
        cover["drawOrder"] = 0
        self.assertEqual(find([label, cover]), [])
        cover.update(drawOrder=2, hidden=True)
        found = find(
            [node("a", interactive=True), cover], checkEvents=True, minTouch=48
        )
        self.assertEqual(
            [i["kind"] for i in found], ["touch-size", "event-interception"]
        )

    def test_font_and_assertions(self):
        text = dict(
            node("text", tmp=dict(fontSize=11, requestedFontSize=20)), graphic="text"
        )
        rules = [
            dict(kind=k, path="text", other="b")
            for k in ("contained", "noOverlap", "order", "align", "minMargin")
        ]
        rules += [dict(kind="visible", path="missing")]
        found = find([text, node("b", 12)], minFontRatio=0.7, assertions=rules)
        self.assertEqual(found[0]["ratio"], 0.55)
        self.assertEqual([i["relation"] for i in found[1:]], [r["kind"] for r in rules])

    def test_waiver_audit(self):
        item = dict(kind="bounds", path="node", case="one", size="30x40")
        rule = dict(item, expires="2026-01-31", reason="intentional bleed")
        self.assertTrue(waiver(item, dict(exemptions=[rule]), date(2026, 1, 31)))
        self.assertFalse(waiver(item, dict(exemptions=[rule]), date(2026, 2, 1)))

    def test_grid_matches_naive_pairs(self):
        for count in (100, 500, 2000):
            index = Neighbors()
            results = []
            naive = []
            for i in range(count):
                left = i * 20 - 80
                box = (left, 0, left + 45, 40)
                results.extend(
                    (j, i) for j in index.peers(box, i) if j * 20 + 45 > i * 20
                )
                naive.extend((j, i) for j in range(i) if j * 20 + 45 > i * 20)
            self.assertEqual(results, naive)

    def test_reference_and_multiple_outliers(self):
        from atlas_relations import compare, profile, outliers, layout_group

        frames = {
            str(x): profile([node("a", x, interactive=True)], 300, 400, {})
            for x in (10, 40)
        }
        self.assertEqual(compare(frames, {}), {})
        self.assertEqual(
            compare(frames, dict(referenceSize="10"))["40"][0]["actual"], 40
        )
        self.assertEqual(len(outliers([20, 10, 10, 40, 10], 3)), 2)
        self.assertFalse(outliers([20, 10, 10, 20], 3))
        self.assertEqual(
            layout_group(
                dict(width=600, height=900),
                "600x900",
                dict(breakpoints=[dict(group="wide", minWidth=600)]),
            ),
            "wide",
        )

    def test_probe_nonmonotonic(self):
        from atlas_relations import minimize

        result = minimize(lambda n: n in (3, 4, 8), 1, 9)
        self.assertEqual(
            (result["failed"], result["passed"], result["exhaustive"]), (3, 2, True)
        )
        self.assertEqual(len(result["transitions"]), 4)

    def test_visible_ink_avoids_padded_label_warning(self):
        label = dict(node("label", x=-10), graphic="text", inkRect=[2, 2, 15, 10])
        self.assertFalse(find([label]))
        self.assertEqual(find([label], strictBounds=True)[0]["kind"], "bounds")
        self.assertTrue(find([label], critical=["label"])[0]["critical"])
        label["inkRect"][0] = -4
        self.assertEqual(find([label])[0]["kind"], "bounds")

    def test_fragment_touching_text_layer_edge(self):
        label = dict(
            node("label", x=-10),
            graphic="text",
            rect=[-10, 20, 140, 32],
            inkRect=[5, 20, 90, 11],
            tmp=dict(fontPixels=32),
        )
        self.assertEqual([i["kind"] for i in find([label])], ["text-clipped"])
        label["inkRect"][1] = 30
        self.assertEqual(find([label]), [])
