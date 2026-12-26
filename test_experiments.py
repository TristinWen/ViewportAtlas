import unittest
from itertools import combinations, product
from atlas_experiments import pairwise, changed


class Experiments(unittest.TestCase):
    def test_coverage(self):
        inputs = dict(
            locale=["zh", "en", "fr"],
            state=["ready", "empty"],
            count=[1, 3, 10],
            phone=[True, False],
        )
        first = dict(locale="zh", state="empty", count=1, phone=False)
        plan = pairwise(inputs, [first])
        self.assertEqual(plan["selected"][0], first)
        self.assertGreater(plan["omitted"], 0)
        for x, y in combinations(inputs, 2):
            self.assertEqual(
                set(product(inputs[x], inputs[y])),
                {(r[x], r[y]) for r in plan["selected"]},
            )

    def test_non_destructive(self):
        original = dict(nodes=dict(label="Hi"), overrides=[1])
        self.assertEqual(changed(original, {"overrides": [2]})["overrides"], [1, 2])
        self.assertEqual(original["overrides"], [1])
