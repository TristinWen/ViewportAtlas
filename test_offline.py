import tempfile
import unittest
from pathlib import Path

from PIL import Image
from offline_ui import Preview, canvas_scale

CARD = """%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!1 &1
GameObject:
  m_Name: Card
--- !u!224 &2
RectTransform:
  m_GameObject: {fileID: 1}
  m_Father: {fileID: 0}
  m_AnchorMin: {x: 0.5, y: 0.5}
  m_AnchorMax: {x: 0.5, y: 0.5}
  m_Pivot: {x: 0.5, y: 0.5}
  m_SizeDelta: {x: 10, y: 20}
  m_AnchoredPosition: {x: 2, y: 3}
--- !u!114 &3
MonoBehaviour:
  m_GameObject: {fileID: 1}
  m_Script: {guid: fe87c0e1cc204ed48ad3b37840f39efc}
  m_Color: {r: 1, g: 0, b: 0, a: 1}
"""


class OfflineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.asset = self.root / "Assets" / "Card.prefab"
        self.asset.parent.mkdir()
        self.asset.write_text(CARD)

    def test_nested_preferred_layout_reaches_parent(self):
        from offline_layout import VERTICAL

        view = Preview(self.root, self.asset)
        parent = view.root
        for label in ("stack", "caption"):
            child = parent.copy()
            parent["m_Children"] = [dict(fileID=label)]
            view.groups[parent["m_GameObject"]["fileID"]] = dict(
                m_Script=dict(guid=VERTICAL),
                m_ChildForceExpandWidth=0,
                m_ChildForceExpandHeight=0,
            )
            view.objects[label] = dict(m_Name=label)
            child.update(m_GameObject=dict(fileID=label), m_SizeDelta=dict(x=0, y=0))
            view.rects[label] = child
            parent = child
        view.texts["caption"] = dict(m_text="one two three four", m_fontSize=16)
        view.elements["caption"] = dict(m_PreferredWidth=65)
        _, _, nodes = view.draw(200, 200, True)
        self.assertEqual(nodes[1]["rect"], nodes[2]["rect"])
        self.assertEqual(nodes[1]["rect"][2], 65)
        self.assertGreater(nodes[1]["rect"][3], 16)

    def test_anchor_and_offset(self):
        image, warnings, nodes = Preview(self.root, self.asset).draw(100, 60)
        self.assertEqual(nodes[0]["rect"], [47, 17, 10, 20])
        self.assertEqual(image.getbbox(), (47, 17, 57, 37))
        self.assertFalse(warnings)

    def test_sprite_rotation(self):
        guid = "a" * 32
        text = CARD.replace(
            "  m_Father:",
            "  m_LocalRotation: {z: -0.7071068, w: 0.7071068}\n  m_Father:",
        )
        self.asset.write_text(
            text + "  m_Sprite: {fileID: 21300000, guid: " + guid + "}\n"
        )
        self.asset.with_suffix(".png.meta").write_text("guid: " + guid)
        Image.new("RGB", (2, 2), "white").save(self.asset.with_suffix(".png"))
        image, warnings, _ = Preview(self.root, self.asset).draw(100, 60)
        self.assertEqual(image.getbbox(), (42, 22, 62, 32))
        self.assertFalse(warnings)

    def test_scaler(self):
        self.assertEqual(
            canvas_scale(
                dict(
                    m_UiScaleMode=1,
                    m_ReferenceResolution=dict(x=100, y=100),
                    m_MatchWidthOrHeight=0.5,
                ),
                400,
                100,
            ),
            2,
        )

    def test_empty_frame(self):
        self.asset.write_text(CARD.replace("a: 1}", "a: 0}"))
        with self.assertRaisesRegex(ValueError, "No visible"):
            Preview(self.root, self.asset).draw(1, 1)
