import unittest
from offline_controls import scrollbar, caption


class Controls(unittest.TestCase):
    def test_step(self):
        rects = {1: {}}
        scrollbar(
            dict(
                m_HandleRect=dict(fileID=1),
                m_Direction=3,
                m_Size=0.25,
                m_NumberOfSteps=3,
            ),
            rects,
            0.4,
        )
        self.assertEqual(rects[1]["m_AnchorMin"]["y"], 0.375)
        self.assertEqual(rects[1]["m_AnchorMax"]["y"], 0.625)

    def test_input(self):
        data = dict(
            m_TextComponent=dict(fileID=1), m_Placeholder=dict(fileID=2), m_InputType=2
        )
        c = {1: {}, 2: {}}
        caption(data, c, {})
        self.assertTrue(c[2]["_visible"])
        caption(data, c, dict(inputText="abc"))
        self.assertEqual(c[1]["m_text"], "***")
        self.assertFalse(c[2]["_visible"])

    def test_dropdown(self):
        c = {1: {}}
        caption(
            dict(
                m_CaptionText=dict(fileID=1),
                m_Options=dict(m_Options=[dict(m_Text="abc"), dict(m_Text="def")]),
            ),
            c,
            dict(value=1),
        )
        self.assertEqual(c[1]["m_text"], "def")
