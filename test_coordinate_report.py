import json
import tempfile
import unittest
from pathlib import Path

from atlas_report import publish


class CoordinateReport(unittest.TestCase):
    def test_trace_switches_spaces_without_scripts_or_image_dependencies(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)
            preview = output / "sample/100x200"
            preview.mkdir(parents=True)
            trace = dict(
                parentRect=[0, 0, 100, 200],
                logicalRect=[10, 120, 30, 50],
                worldCorners=[[10, 30], [40, 30], [40, 80], [10, 80]],
                anchors=[dict(x=0.5, y=1)] * 2,
            )
            node = dict(
                path="Card/<img>", canvasScale=2, rect=[10, 30, 30, 50], trace=trace
            )
            (preview / "offline.json").write_text(json.dumps(dict(nodes=[node])))
            row = dict(case="sample", width=100, height=200, geometryOnly=True)
            html = Path(publish(output, [row], [])).read_text("utf8")
            self.assertNotIn("Coordinates &amp; anchors", html)
            row["trace"] = True
            page = Path(publish(output, [row], [])).read_text("utf8")
            self.assertNotIn("<script", page)
            self.assertNotIn("offline.png", page)
            self.assertIn("Card/&lt;img&gt;", page)
            self.assertIn("5, 60, 15, 25", page)
            self.assertIn("0.1, 0.15", page)
            self.assertIn('cx="50.0" cy="0.0"', page)
            self.assertIn('class="use-fraction"', page)
