"""Shareable evidence is regenerated from the source, with masks before resampling."""

from contextlib import contextmanager
from fnmatch import fnmatchcase
from io import BytesIO
import json
import math
from pathlib import Path
import re
from shutil import copyfileobj
from tempfile import TemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image, ImageDraw


def rectangle(value):
    if (not isinstance(value,(list,tuple)) or len(value)!=4
            or not all(type(x) in (int,float) and math.isfinite(x) for x in value)):
        raise ValueError("Invalid evidence rectangle")
    return list(value)


def rule_name(value):
    if not isinstance(value,str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,63}",value):
        raise ValueError("Invalid evidence rule")
    return value


def screen(value):
    if not isinstance(value,str) or not re.fullmatch("[0-9]{1,6}x[0-9]{1,6}",value):
        raise ValueError("Invalid evidence dimensions")
    return value


def masks(path,rows):
    if path is None:
        return []
    data = json.loads(Path(path).read_bytes())
    rules = data.get("masks") if isinstance(data,dict) else data
    if not isinstance(rules,list) or not rules:
        raise ValueError("Provide a nonempty masks list")
    for r in rules:
        if (not isinstance(r,dict) or set(r)-{"case","size","rect","node"}
                or ("rect" in r)==("node" in r)):
            raise ValueError("Masks accept case, size and one of rect or node")
        if "rect" in r and min(rectangle(r["rect"])[2:]) <= 0:
            raise ValueError("Mask must have positive area")
        if "node" in r and (not isinstance(r["node"],str) or not r["node"]):
            raise ValueError("Mask requires a node pattern")
        if not any(_matches(r,row) for row in rows):
            raise ValueError("Mask scope not found")
    return rules


def _matches(rule,row):
    return rule.get("case",row["case"])==row["case"] and rule.get("size",f"{row['width']}x{row['height']}")==f"{row['width']}x{row['height']}"


@contextmanager
def safe_archive(destination):
    # A bad mask must never leave a partially unredacted zip at destination.
    with TemporaryFile() as buffer:
        with ZipFile(buffer,"w",compression=ZIP_DEFLATED) as archive:
            yield archive
        buffer.seek(0)
        with destination.open("xb") as output:
            copyfileobj(buffer,output)


def image_crop(folder,row,rect,nodes,rules):
    x,y,w,h=rectangle(rect)
    width,height=row["width"],row["height"]
    if x+w<=0 or y+h<=0 or x>=width or y>=height or min(w,h)<=0:
        return None
    source=folder/"offline.png"
    if source.resolve()!=source or row.get("geometryOnly"):
        raise ValueError("No current image for shareable evidence")
    masks_for_frame=[]
    for rule in rules:
        if not _matches(rule,row):
            continue
        if "rect" in rule:
            masks_for_frame.append(rule["rect"])
        else:
            found=[n for n in nodes if fnmatchcase(n["path"],rule["node"])]
            if not found:
                raise ValueError("No matching node for mask")
            for node in found:
                masks_for_frame.append(node["rect"])
                if node.get("inkRect"):
                    masks_for_frame.append(node["inkRect"])
    left,top=max(0,math.floor(x-32)),max(0,math.floor(y-32))
    right,bottom=min(width,math.ceil(x+w+32)),min(height,math.ceil(y+h+32))
    with Image.open(source) as im:
        if im.size!=(width,height):
            raise ValueError("Stale image dimensions")
        pixels=im.crop((left,top,right,bottom)).convert("RGBA")
        crop=Image.new("RGB",pixels.size,"black")
        crop.paste(pixels,mask=pixels.getchannel("A"))
    crop.info.clear()
    draw=ImageDraw.Draw(crop)
    for rect in masks_for_frame:
        x,y,w,h=rectangle(rect)
        if min(w,h)<=0:
            raise ValueError("Cannot mask a collapsed rectangle")
        draw.rectangle((math.floor(x)-left-1,math.floor(y)-top-1,
                        math.ceil(x+w)-left+1,math.ceil(y+h)-top+1),fill="black")
    crop.thumbnail((512,512))
    data=BytesIO()
    crop.save(data,"PNG")
    return data.getvalue()
