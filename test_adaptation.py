import unittest
from atlas_checks import detect, classify
from atlas_relations import compare, profile


def control(name, x=20, y=20):
    return dict(
        path="Panel/" + name,
        fileID=name,
        rect=[x, y, 40, 40],
        graphic="image",
        interactive=True,
    )


class AdaptationTests(unittest.TestCase):
    def detect(self, *nodes):
        return detect(dict(nodes=nodes, warnings=[]), 300, 400, {})

    def test_scroll_exempts_only_movable_axis(self):
        n = dict(
            control("buy"),
            clip=[0, 40, 100, 140],
            masked=True,
            scrollAxes=[False, True],
        )
        self.assertEqual(self.detect(n), [])
        n["clip"][0] = 30
        (item,) = self.detect(n)
        self.assertEqual(
            (item["kind"], item["pixels"], classify(item)),
            ("control-clipped", 10, ("high", "geometry")),
        )

    def test_overlap_requires_visible_intersection(self):
        a, b = control("a"), control("b", 50)
        self.assertEqual([i["kind"] for i in self.detect(a, b)], ["control-overlap"])
        b["interactive"] = False
        self.assertFalse(self.detect(a, b))
        b.update(interactive=True, masked=True, clip=[60, 0, 200, 300])
        self.assertNotIn("control-overlap", [i["kind"] for i in self.detect(a, b)])

    def test_sprite_stretch(self):
        n = dict(control("icon"), interactive=False, sourceSize=[128, 128])
        self.assertFalse(self.detect(n))
        n["rect"][2] = 80
        self.assertEqual(self.detect(n)[0]["kind"], "image-stretch")

    def test_one_outlier_with_scaled_controls(self):
        samples = {}
        for i, scale in enumerate((1, 2, 3)):
            nodes = [
                dict(control("a"), canvasScale=scale),
                control("b", 90, 40 if i == 2 else 20),
            ]
            for n in nodes:
                n["rect"] = [v * scale for v in n["rect"]]
            samples[str(i)] = profile(nodes, 300 * scale, 400 * scale, {})
        self.assertFalse(compare(dict(list(samples.items())[:2]), {}))
        hits = compare(samples, {})
        self.assertEqual(set(hits), {"2"})
        self.assertEqual(
            {i["kind"] for i in hits["2"]}, {"alignment-drift", "edge-drift"}
        )
        samples["2"][1]["unit"][:2] = [110, 20]
        self.assertEqual(
            [i["kind"] for i in compare(samples, {})["2"]], ["spacing-drift"]
        )

    def test_ink_overlap_not_layout_overlap(self):
        a, b = [dict(control(k), graphic="text", interactive=False) for k in ("a", "b")]
        a["inkRect"] = [20, 20, 15, 20]
        for ink in (None, [40, 20, 15, 20]):
            b["inkRect"] = ink
            self.assertFalse(self.detect(a, b))
        b["inkRect"] = [26, 20, 15, 20]
        self.assertEqual(self.detect(a, b)[0]["kind"], "text-overlap")

    def test_centered_panel_margins_and_true_drift(self):
        samples = {
            str(w): profile([control("close", w // 2 + 90)], w, 600, {})
            for w in (300, 310, 500)
        }
        # Two widths need identical margins for the outlier rule.
        samples["310"] = profile([control("close", 241)], 302, 610, {})
        self.assertFalse(compare(samples, {}))
        samples["500"] = profile([control("close", 300)], 500, 600, {})
        self.assertEqual(compare(samples, {})["500"][0]["relation"], "right")

    def test_passive_bleed_still_checks_controls_and_offscreen(self):
        n = dict(
            control("art"),
            rect=[-5, 0, 200, 120],
            passiveLeaf=True,
            ignoreLayout=True,
            interactive=False,
        )
        self.assertFalse(self.detect(n))
        self.assertTrue(
            detect(dict(nodes=[n], warnings=[]), 300, 400, dict(strictBounds=True))
        )
        n.update(rawImage=True, rect=[-100, 0, 500, 400])
        self.assertFalse(self.detect(n))
        self.assertTrue(self.detect(dict(n, interactive=True)))
        self.assertEqual(
            self.detect(dict(n, rect=[400, 0, 200, 120]))[0]["kind"], "offscreen"
        )
