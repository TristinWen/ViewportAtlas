import unittest
from atlas_reference import canvas_mismatch


class Receipt(unittest.TestCase):
    def test_observed_vs_planned(self):
        canvas = dict(reference=[100, 200], scale=1.25, fillRoot=True)
        editor = dict(canvas, context="isolated-preview", rootSize=[100, 200])

        def check(**changes):
            return canvas_mismatch(
                dict(canvas=canvas), dict(editor=dict(editor, **changes)), (125, 250)
            )

        self.assertIsNone(check(scale=1.2500001))
        for change in [
            dict(reference=[200, 100]),
            dict(fillRoot=False),
            dict(scale=1),
            dict(scale=float("nan")),
            dict(rootSize=[100, 205]),
            dict(context="play"),
        ]:
            with self.subTest(change=change):
                self.assertTrue(check(**change))
