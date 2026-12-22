import unittest
from offline_text import measure_lines, fit_text, layout_text


class RichTests(unittest.TestCase):
    def lines(self, text, **opts):
        return measure_lines(
            dict(m_text=text, m_fontSize=20, **opts), 500, 1, None, [], ""
        )[2]

    def test_tags(self):
        lines = self.lines("<#abcd>A<color=#ff000040>B</color>C<br/><alpha=#10>D")
        self.assertEqual([c[1][3] for c in lines[0]], [221, 64, 221])
        self.assertEqual(lines[1][0][1][3], 16)

    def test_literal(self):
        for line in (
            self.lines("<br>", m_isRichText=0),
            self.lines("<noparse><br></noparse>"),
        ):
            self.assertEqual("".join(t[0] for t in line[0]), "<br>")

    def test_height(self):
        data = dict(
            m_fontSize=20, m_text="A\r\nB", _preview_style=dict(line_height=1.5)
        )
        box = fit_text(
            data, (0, 0, 100, 10), dict(y=0.5), dict(m_VerticalFit=2), 1, None, [], ""
        )
        self.assertEqual(box[3], 50)
        self.assertEqual(layout_text(data, 100, 50, 1, None, [], "")[-1], 30)
