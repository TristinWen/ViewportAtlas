import unittest
from offline_controls import slider, tint


class Controls(unittest.TestCase):
    def test_reverse_slider(self):
        rects = {1: {"m_GameObject": {"fileID": 2}}, 3: {}}
        slider(
            dict(
                m_FillRect=dict(fileID=1),
                m_HandleRect=dict(fileID=3),
                m_Direction=3,
                m_Value=0.25,
            ),
            rects,
            {},
        )
        self.assertEqual(rects[1]["m_AnchorMin"]["y"], 0.75)
        self.assertEqual(rects[3]["m_AnchorMax"]["y"], 0.75)

    def test_filled(self):
        graphic = {"m_Type": 3}
        slider(
            dict(m_FillRect=dict(fileID=1)),
            {1: {"m_GameObject": {"fileID": 2}}},
            {2: [graphic]},
            0.6,
        )
        self.assertEqual(graphic["m_FillAmount"], 0.6)

    def test_pressed(self):
        graphic = {}
        tint(
            {"m_Colors": {"m_PressedColor": dict.fromkeys("rgba", 0.2)}},
            graphic,
            "pressed",
        )
        self.assertEqual(graphic["_tint"]["a"], 0.2)
