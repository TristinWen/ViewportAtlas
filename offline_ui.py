"""Static UGUI subset. No Unity imports or project code execution."""
import math
import re
from collections import defaultdict
from pathlib import Path

from offline_sprite import texture
from offline_text import paint_text
from offline_layout import HORIZONTAL, VERTICAL, arrange
import yaml
from PIL import Image, ImageChops

IMAGE = "fe87c0e1cc204ed48ad3b37840f39efc"
SCALER = "0cd44c1031e13a943bb63640046fad76"
HEADER = re.compile(r"^--- !u!\d+ &(-?\d+).*$", re.M)


def bounds(parent, rect, scale):
    # Bottom-left coordinates until the final rasterization step.
    result = []
    for axis, start, extent in zip("xy", parent[:2], parent[2:]):
        low = rect["m_AnchorMin"][axis]
        high = rect["m_AnchorMax"][axis]
        delta = rect["m_SizeDelta"][axis] * scale
        offset = rect["m_AnchoredPosition"][axis] * scale
        result.append((start + extent*low + offset - delta*rect["m_Pivot"][axis],
                       extent*(high-low) + delta))
    return (*[v[0] for v in result], *[v[1] for v in result])


def canvas_scale(c, w, h):
    mode = c.get("m_UiScaleMode", 0)
    if mode == 0:
        return c.get("m_ScaleFactor", 1)
    if mode != 1:
        raise ValueError("Physical DPI scaling requires a device profile")
    ref = c["m_ReferenceResolution"]
    x, y = w/ref["x"], h/ref["y"]
    match = c.get("m_MatchWidthOrHeight", 0)
    return (x**(1-match)*y**match, min(x,y), max(x,y))[c.get("m_ScreenMatchMode",0)]


def find_sprites(root, wanted):
    found = {}
    for base in (root/"Assets", root/"Packages"):
        if not wanted:
            break
        for meta in base.rglob("*.meta"):
            if not meta.name.lower().endswith((".png.meta",".jpg.meta",".jpeg.meta")) or not meta.resolve().is_relative_to(root):
                continue
            with meta.open("rb") as f:
                match = re.search(rb"(?m)^guid: ([a-f0-9]{32})", f.read(512))
            guid = match[1].decode() if match else None
            png = meta.with_suffix("").resolve()
            if guid in wanted and png.is_relative_to(root) and png.is_file():
                found[guid] = png
                wanted.remove(guid)
                if not wanted:
                    return found
    return found


class Preview:
    def __init__(self, root: Path, prefab: Path, font=None):
        self.font = font
        self.texts = {}
        parts = HEADER.split(prefab.read_text(encoding="utf-8-sig"))
        self.rects, self.objects = {}, {}
        self.images = defaultdict(list)
        self.warnings = []
        self.scaler = {}
        self.groups, self.elements = {}, {}
        wanted = set()
        scripts = []
        for key, text in zip(parts[1::2], parts[2::2]):
            (kind, data), = yaml.safe_load(text).items()
            if kind == "GameObject":
                self.objects[int(key)] = data
            elif kind == "RectTransform":
                self.rects[int(key)] = data
            elif kind == "MonoBehaviour" and data.get("m_Enabled",1):
                scripts.append(data)
            elif kind != "CanvasRenderer":
                self.warnings.append("Not simulated: " + kind)
        roots = [r for r in self.rects.values() if not r["m_Father"]["fileID"]]
        if len(roots) != 1:
            raise ValueError("Expected one standalone RectTransform root")
        self.root = roots[0]
        for data in scripts:
            obj = data["m_GameObject"]["fileID"]
            script = data["m_Script"].get("guid")
            name = self.objects[obj]["m_Name"]
            if script in (HORIZONTAL, VERTICAL):
                self.groups[obj] = data
            elif "m_PreferredWidth" in data and "m_IgnoreLayout" in data:
                self.elements[obj] = data
            elif "m_text" in data and "m_fontSize" in data or "m_FontData" in data and "m_Text" in data:
                self.texts[obj] = data
            elif script == IMAGE or ("m_Color" in data and ("m_Sprite" in data or "m_Texture" in data and "m_UVRect" in data)):
                self.images[obj].append(data)
                sprite = data.get("m_Sprite",data.get("m_Texture",{}))
                if sprite.get("guid"):
                    wanted.add(sprite["guid"])
                if data.get("m_Type",0) not in (0,1) or data.get("m_Material",{}).get("fileID"):
                    self.warnings.append(f"{name}: approximate simple Image")
            elif script == SCALER and obj == self.root["m_GameObject"]["fileID"]:
                self.scaler = data
            else:
                self.warnings.append(f"{name}: unhandled script {script}")
        self.paths = find_sprites(root.resolve(), wanted)

    def draw(self, w, h, fill=False):
        canvas = Image.new("RGBA",(w,h))
        scale = canvas_scale(self.scaler,w,h)
        warnings, nodes = self.warnings.copy(), []
        seen = set()

        def visit(rect, parent, prefix, assigned=None):
            obj = rect["m_GameObject"]["fileID"]
            if obj in seen:
                raise ValueError("Duplicate or cyclic RectTransform")
            seen.add(obj)
            go = self.objects[obj]
            if prefix and not go.get("m_IsActive",1):
                return
            path = prefix + str(go["m_Name"])
            rot = rect.get("m_LocalRotation", {})
            angle = math.degrees(2*math.atan2(rot.get("z",0),rot.get("w",1)))
            if rot.get("x") or rot.get("y") or (angle and rect.get("m_Children")) or any(
                    rect.get("m_LocalScale",{}).get(k,1)!=1 for k in "xy"):
                warnings.append(path + ": unsupported transform")
                angle = 0
            box = assigned or (parent if fill and not prefix else bounds(parent, rect, scale))
            x,y,width,height = box
            left,top = round(x), round(h-y-height)
            rw,rh = round(x+width)-left,round(h-y)-top
            nodes.append(dict(path=path,fileID=str(obj),rect=[left,top,rw,rh]))
            for graphic in self.images[obj]:
                if min(rw,rh)<=0:
                    continue
                if rw*rh>32000000:
                    raise ValueError("Image exceeds pixel budget")
                ref = graphic.get("m_Sprite",graphic.get("m_Texture",{}))
                color = tuple(max(0,min(255,round(graphic["m_Color"][c]*255))) for c in "rgba")
                layer = Image.new("RGBA",(rw,rh),color)
                if ref.get("fileID"):
                    png = self.paths.get(ref.get("guid"))
                    if not png or ref["fileID"] not in (21300000,2800000):
                        warnings.append(path + ": missing or multi-sprite texture")
                        continue
                    layer = ImageChops.multiply(texture(png,(rw,rh),graphic,scale,warnings,path),layer)
                dx, dy = left, top
                if angle:
                    pivot = rect["m_Pivot"]
                    if pivot != {"x":0.5,"y":0.5}:
                        warnings.append(path + ": noncentral rotation ignored")
                    else:
                        layer = layer.rotate(round(angle,5),Image.Resampling.BICUBIC,expand=True)
                        dx += (rw-layer.width)//2
                        dy += (rh-layer.height)//2
                canvas.alpha_composite(layer,(dx,dy))
            if obj in self.texts and min(rw,rh)>0:
                if rw*rh > 32000000:
                    raise ValueError("Text exceeds pixel budget")
                layer = paint_text(self.texts[obj],(rw,rh),scale,self.font,warnings,path)
                canvas.alpha_composite(layer,(left,top))
            children = rect.get("m_Children") or []
            positions = {}
            if obj in self.groups:
                entries = []
                for child in children:
                    target = self.rects.get(child["fileID"])
                    if target:
                        key = target["m_GameObject"]["fileID"]
                        element = self.elements.get(key, {})
                        if self.objects[key].get("m_IsActive",1) and not element.get("m_IgnoreLayout"):
                            entries.append((key,target,element))
                positions = arrange(self.groups[obj],entries,box,scale)
            for child in children:
                target = self.rects.get(child["fileID"])
                if target:
                    visit(target,box,path+"/",positions.get(target["m_GameObject"]["fileID"]))
                else:
                    warnings.append(path + ": unresolved child")

        visit(self.root,(0,0,w,h),"")
        if not canvas.getbbox():
            raise ValueError("No visible supported graphics. " + "; ".join(warnings[:4]))
        return canvas, warnings, nodes
