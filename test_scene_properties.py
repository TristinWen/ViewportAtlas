import unittest
from composition_plan import operations, capabilities, snapshot
from offline_overrides import for_frame
from test_group_measure import GroupMeasureTests as _Fixture


class SceneProperties(unittest.TestCase):
    def test_shared_overrides(self):
        _Fixture.setUp(self)
        data = dict(
            nodes={"Title": {"fontSize": 12}},
            overrides=[
                dict(path="List", padding=[2, 4, 6, 8], spacing=10),
                dict(path="Title", fontSize=17, when=dict(maxWidth=150)),
                dict(path="Row", active=False, when=dict(family="phone")),
            ],
        )
        self.view.configure(data)
        small = for_frame(self.view, 100, 200, dict(family="phone"))
        self.assertFalse(small.objects["Row"]["m_IsActive"])
        self.assertEqual(small.groups["List"]["m_Padding"]["m_Bottom"], 8)
        self.assertEqual(small.texts["Title"]["m_fontSize"], 17)
        wide = for_frame(self.view, 300, 200)
        self.assertEqual(wide.texts["Title"]["m_fontSize"], 12)
        self.assertNotIn("m_IsActive", wide.objects["Row"])
        caps = capabilities(data, strict=True)
        self.assertTrue(all(row["native"] and row["offline"] for row in caps))
        self.assertEqual(
            operations(None, data, 100, 200)[-1], ["fontSize", "Title", "17"]
        )
        self.assertEqual(
            snapshot(data, 100, 200)["plan"]["nodes"]["Title"]["fontSize"], 17
        )

    def test_reject_unknown_and_control_commands(self):
        fields = dict(state="pressed", value=0.5, isOn=True, inputText="Sample")
        data = dict(nodes={"Control": fields})
        self.assertEqual(len(operations(None, data, 100, 100)), 4)
        fields["unsupported"] = 1
        with self.assertRaisesRegex(ValueError, "unsupported"):
            capabilities(data, strict=True)
