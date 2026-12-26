import unittest

from atlas_devices import device_bounds
from atlas_stages import finish_scene


class DeviceAccess(unittest.TestCase):
    def test_overlapping_keyboard_hinge_and_floating_regions_are_counted_once(self):
        bounds = device_bounds(
            dict(
                hinge=[45, 0, 10, 200],
                keyboardHeight=80,
                floatingWindows=[[0, 140, 100, 20]],
            ),
            100,
            200,
        )
        field = dict(controlKind="input", interactive=True, rect=[0, 100, 100, 100])
        button = dict(controlKind="button", interactive=True, rect=[10, 155, 25, 20])
        finish_scene([bounds, field, button], {}, False)
        self.assertEqual(field["access"]["uncoveredPixels"], 1800)
        self.assertEqual(field["access"]["status"], "partial")
        self.assertFalse(button["access"]["canInteract"])
        self.assertEqual(button["access"]["blockers"], ["keyboard"])

    def test_split_window_and_invalid_device(self):
        bounds = device_bounds(dict(splitViewport=[20, 10, 80, 180]), 100, 200)
        field = dict(controlKind="input", interactive=True, rect=[0, 0, 100, 200])
        finish_scene([bounds, field], {}, False)
        self.assertEqual(tuple(field["access"]["largestRegion"]), (20, 10, 80, 180))
        with self.assertRaises(ValueError):
            device_bounds(dict(keyboardHeight=201), 100, 200)

    def test_modal_scene_tracks_order_and_known_focus(self):
        from atlas_scenarios import expand_suite

        layer = dict(
            mount="Host", prefab="Assets/Card.prefab", modal=True, layer="dialog"
        )
        config = dict(cases=[dict(id="ui", sceneStack=[layer], sceneFocus="Host/Edit")])
        data = expand_suite(config)["cases"][0]["data"]
        self.assertNotIn("modal", data["composition"][0])
        nodes = [
            dict(path="Host", drawOrder=0),
            dict(
                path="Host/Edit",
                drawOrder=1,
                rect=[0, 0, 10, 10],
                interactive=True,
                controlKind="input",
            ),
            dict(
                path="Host/[mount:0]/Dialog",
                drawOrder=2,
                rect=[0, 0, 40, 60],
                interactive=True,
                controlKind="button",
            ),
        ]
        finish_scene(nodes, data["sceneContext"], False)
        self.assertEqual(nodes[0]["scene"]["focusStatus"], "blocked")
        self.assertEqual(nodes[1]["access"]["blockedBy"], nodes[2]["path"])
        self.assertTrue(nodes[2]["access"]["canInteract"])
        self.assertEqual(nodes[2]["sceneLayer"], "dialog")
