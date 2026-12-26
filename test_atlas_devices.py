import unittest
from atlas_devices import (
    device_for,
    profile_sizes,
    device_bounds,
    scaling,
    find_breakpoint,
)
from composition_plan import operations


class DeviceTests(unittest.TestCase):
    def test_profile_and_insets(self):
        config = dict(
            profile="phones",
            profiles=dict(
                phones=dict(
                    sizes=["100x200"],
                    devices={
                        "100x200": dict(
                            family="phone",
                            safeInsets=[0, 10, 0, 2],
                            occlusions=[dict(kind="keyboard", rect=[0, 120, 100, 80])],
                        )
                    },
                )
            ),
        )
        self.assertEqual(profile_sizes(config), ["100x200"])
        device = device_for(config, 100, 200)
        bounds = device_bounds(device, 100, 200)
        self.assertEqual(bounds["safeRect"], [0, 10, 100, 188])
        self.assertEqual(bounds["occlusionTypes"], ["keyboard"])

    def test_physical_and_external(self):
        scaler = dict(m_UiScaleMode=2, m_PhysicalUnit=1, m_FallbackScreenDPI=254)
        value, info = scaling(scaler, 100, 200)
        self.assertEqual(value, 10)
        self.assertTrue(info["estimated"])
        self.assertEqual(scaling(scaler, 100, 200, device=dict(dpi=127))[0], 5)
        self.assertEqual(scaling(scaler, 100, 200, (50, 50))[0], 2)
        self.assertEqual(
            scaling(scaler, 100, 200, (50, 50), device=dict(scaleMode="shrink"))[0], 4
        )

    def test_boundaries_and_priority(self):
        rule = dict(path="A", when=dict(family="phone", minAspect=0.5, maxWidth=150))
        data = dict(
            overrides=[dict(rule, priority=1, pivot=[0, 0]), dict(rule, pivot=[1, 1])]
        )
        for width in (99, 100, 150, 151):
            ops = operations(None, data, width, 200, dict(family="phone"))
            self.assertEqual(len(ops), 2 if 100 <= width <= 150 else 0)
            if ops:
                self.assertEqual(ops[-1][-1], "0")
        self.assertFalse(operations(None, data, 100, 200))
        self.assertEqual(
            find_breakpoint(lambda w, h: w >= 142, 100, 200, 200)["failure"], [142, 200]
        )
