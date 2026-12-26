from pathlib import Path
import tempfile
import unittest

from offline_layout import VERTICAL
from offline_ui import Preview
from test_offline import CARD


class GroupMeasureTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        prefab = root / "Assets/Card.prefab"
        prefab.parent.mkdir()
        prefab.write_text(CARD)
        view = self.view = Preview(root, prefab)
        parent = view.root
        for name in ("List", "Row", "Title"):
            obj = parent["m_GameObject"]["fileID"]
            view.groups[obj] = dict(
                m_Script=dict(guid=VERTICAL), m_ChildForceExpandHeight=0
            )
            view.objects[name] = dict(m_Name=name)
            child = view.root.copy()
            child.update(
                m_GameObject=dict(fileID=name),
                m_SizeDelta=dict(x=190, y=15),
                m_Children=[],
            )
            parent["m_Children"] = [dict(fileID=name)]
            view.rects[name] = child
            parent = child
        view.texts["Title"] = dict(m_text="A long player name " * 3, m_fontSize=14)
        view.fitters[1] = dict(m_VerticalFit=2)

    def test_nested_nonzero_text_reflows(self):
        narrow, wide = (self.view.draw(w, 400, True)[2] for w in (90, 360))
        self.assertGreater(narrow[-1]["rect"][3], wide[-1]["rect"][3])
        for nodes in (narrow, wide):
            self.assertEqual(len({tuple(n["rect"]) for n in nodes}), 1)
            self.assertFalse(nodes[-1]["tmp"]["overflowFlag"])

    def test_cycle_has_path(self):
        self.view.rects["Row"]["m_Children"] = [dict(fileID="List")]
        with self.assertRaisesRegex(ValueError, "Cyclic layout group: .*List/Row/List"):
            self.view.draw(90, 400, True)

    def test_composed_rows_fit_after_parent_allocation(self):
        view = self.view
        view.root["m_Children"] = []
        row = dict(
            mount="Card",
            prefab="Assets/Card.prefab",
            layouts={"Card": {"axis": "vertical"}},
            fitHeight={"from": "Card", "min": 0},
        )
        view.configure(dict(composition=[row, row]))
        for child in view.mounts[1]:
            child.groups[1] = view.groups[1]
            child.objects["Title"] = view.objects["Title"]
            child.rects["Title"] = view.rects["Title"]
            child.root["m_Children"] = [dict(fileID="Title")]
            child.texts["Title"] = view.texts["Title"]
        heights = []
        for w in (90, 360):
            nodes = view.draw(w, 400, True)[2]
            heights.append(nodes[0]["rect"][3])
            self.assertEqual(
                nodes[0]["rect"][3], nodes[1]["rect"][3] + nodes[3]["rect"][3]
            )
            self.assertEqual(nodes[1]["rect"], nodes[2]["rect"])
            self.assertEqual(nodes[3]["rect"], nodes[4]["rect"])
        self.assertGreater(*heights)

    def test_keys_survive_reordering(self):
        view = self.view
        spec = dict(mount="Card", prefab="Assets/Card.prefab")
        view.configure(dict(composition=[dict(spec, key=k) for k in ("a", "b")]))

        def ids():
            return {
                n["itemKey"]: n["stableId"]
                for n in view.draw(100, 300, True)[2]
                if "itemKey" in n
            }

        first = ids()
        view.mounts[1].reverse()
        self.assertEqual(ids(), first)
        self.assertNotEqual(first["a"], first["b"])
        with self.assertRaisesRegex(ValueError, "Duplicate item key"):
            view.configure(dict(composition=[dict(spec, key="b")]))

    def test_redaction_uses_line_lengths_only(self):
        self.view.texts["Title"]["m_text"] = "secret\r\nname"
        node = self.view.draw(100, 300, True, geometry_only=True)[2][-1]
        self.assertEqual(node["textLines"], [6, 4])
        self.assertEqual(node["textLength"], 12)
        self.assertNotIn("secret", str(node))

    def test_horizontal_remeasure_never_changes_width(self):
        from offline_measure import preferred_text

        label = dict(m_text="A long name, small cell", m_fontSize=16)
        rect = dict(m_SizeDelta=dict(x=200, y=14))
        first = preferred_text(label, rect, {}, {}, 1, None, [], "Name")
        second = preferred_text(label, rect, first, {}, 1, None, [], "Name", width=40)
        self.assertEqual(first["m_PreferredWidth"], second["m_PreferredWidth"])
        self.assertGreater(second["m_PreferredHeight"], 16)
