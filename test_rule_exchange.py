import unittest

from layout_rules import apply, number


class RuleTraceTests(unittest.TestCase):
    def test_versioned_events_and_conflicts(self):
        log = []
        rule = dict(
            source="Assets/S.cs",
            steps=[
                dict(when=["<", "screen.w", 200], set=dict(pivot=[0, 0])),
                dict(
                    let=dict(m=["/", "screen.w", 200]),
                    set=dict(pivot=["variables.m", 0]),
                ),
                dict(when=0, set=dict(pivot=[1, 1])),
            ],
        )
        rect = apply([({}, rule)], {}, (100, 200), (0, 0, 100, 200), 1, trace=log)
        self.assertEqual(rect["m_Pivot"]["x"], 0.5)
        self.assertEqual(log[1]["conflicts"], ["m_Pivot"])
        self.assertFalse(log[2]["matched"])

    def test_arithmetic_and_nesting_guard(self):
        expr = 0
        for _ in range(42):
            expr = ["+", 1, expr]
        for item in (expr, ["/", 1, 0], ["exec", 1, 1]):
            with self.assertRaises(ValueError):
                number(item, {})
