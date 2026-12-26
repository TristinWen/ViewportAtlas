"""Reusable public Orbit controls. Mutate only the in-memory model for each fault."""

from pathlib import Path
from unittest import TestCase

from atlas_checks import detect
from offline_ui import Preview


ORBIT = Path(__file__).resolve().parent / "examples/orbit"


def observe(fault=None, nested=False):
    model = Preview(ORBIT, ORBIT / "Assets/Orbit.prefab")
    mark = model.rects[31]
    if nested:
        root = model.rects[11]
        root["m_Children"] = [c for c in root["m_Children"] if c["fileID"] != 41]
        mark["m_Children"] = [dict(fileID=41)]
        mark["m_SizeDelta"] = dict(x=255, y=80)
        model.rects[41]["m_Father"]["fileID"] = 31
    if fault == "anchor":
        for field in ("m_AnchorMin", "m_AnchorMax"):
            mark[field]["x"] = 1
    elif fault == "margin":
        mark["m_AnchoredPosition"]["x"] = -14
    elif fault == "characters":
        model.texts[40]["m_text"] = "W" * 90
    elif fault in ("parent", "mask"):
        mark["m_SizeDelta"]["x"] = 130
        if fault == "mask":
            model.masks[30] = {}
    image, warnings, nodes = model.draw(480, 800)
    image.close()
    return dict(warnings=warnings, nodes=nodes)


def findings(frame):
    return {
        (item["path"], item["kind"])
        for item in detect(frame, 480, 800, dict(checkParent=True, checkOcclusion=True))
    }


class OrbitFaults(TestCase):
    def test_single_property_faults(self):
        mark, caption = "Orbit/Mark", "Orbit/Game"
        for fault, path, rule in (
            ("anchor", mark, "offscreen"),
            ("margin", mark, "bounds"),
            ("characters", caption, "text-width"),
            ("parent", mark + "/Game", "parent-overflow"),
        ):
            with self.subTest(fault=fault):
                target = path, rule
                nested = fault == "parent"
                self.assertNotIn(target, findings(observe(nested=nested)))
                self.assertIn(target, findings(observe(fault, nested)))

    def test_clipping_source_replaces_parent_warning(self):
        target = "Orbit/Mark/Game", "text-clipped"
        self.assertNotIn(target, findings(observe("parent", True)))
        self.assertIn(target, findings(observe("mask", True)))

    def test_paint_order_alone_changes_occlusion(self):
        frame = observe()
        title = next(n for n in frame["nodes"] if n["path"] == "Orbit/Game")
        panel = next(n for n in frame["nodes"] if n["path"] == "Orbit/Panorama")
        frame["nodes"] = [panel, title]
        title["drawOrder"] = 1
        panel.update(drawOrder=0, alphaCoverage=1.0)
        target = title["path"], "text-obscured"
        self.assertNotIn(target, findings(frame))
        panel["drawOrder"] = 2
        self.assertIn(target, findings(frame))
