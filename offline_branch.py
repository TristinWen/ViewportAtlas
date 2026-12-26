"""Exact replay of small, fully opaque image branches in one render request."""

from copy import deepcopy
from hashlib import sha256

PIXEL_FIELDS = ("alphaRect", "alphaCoverage", "alphaGrid", "texture", "sourceSize")


def static_branch(view, rect, children, values, mounts, frame):
    """Accept only simple parent + image leaves, without deferred effects."""
    targets = [rect]
    for link in children:
        child = view.rects.get(link["fileID"])
        if not child or child.get("m_Children"):
            return None
        targets.append(child)
    inputs = [frame, view.linear, view.index.platform]
    for target in targets:
        key = target["m_GameObject"]["fileID"]
        images = view.images.get(key)
        if (
            not images
            or len(images) != 1
            or key in values
            or not view.objects[key].get("m_IsActive", 1)
            or key in view.texts
            or key in view.groups
            or key in view.repeaters
            or key in view.opacity
            or key in view.masks
            or key in view.stencils
            or key in view.controls
            or key in view.aspects
            or key in view.scroll_positions
            or key in view.canvases
            or key in view.bindings
            or view.effects.get(key)
            or mounts.get((id(view), key))
        ):
            return None
        rot = target.get("m_LocalRotation") or {}
        scale = target.get("m_LocalScale") or {}
        if any(rot.get(c) for c in "xyz") or any(scale.get(c, 1) != 1 for c in "xy"):
            return None
        graphic = images[0]
        if (
            "_material" in graphic
            or "_tint" in graphic
            or graphic.get("preview_image")
            or not graphic.get("_visible", 1)
            or graphic.get("m_Type", 0)
        ):
            return None
        ref = graphic.get("m_Sprite", graphic.get("m_Texture", {}))
        asset = view.paths.get(ref.get("guid"))
        if ref.get("fileID") and (not asset or asset.suffix.lower() == ".asset"):
            return None
        inputs.append((target, graphic, asset))
    return sha256(repr(inputs).encode("utf8")).digest()


def save_branch(cache, key, canvas, nodes, area):
    x, y, w, h = area
    if not nodes or nodes[0].get("alphaRect") != area:
        return
    metadata = []
    for node in nodes:
        bounds = node.get("alphaRect")
        if not bounds or node.get("unknownTextureArea"):
            return
        l, t, width, height = bounds
        if l < x or t < y or l + width > x + w or t + height > y + h:
            return
        metadata.append(
            {field: deepcopy(node[field]) for field in PIXEL_FIELDS if field in node}
        )
    pixels = canvas.crop((x, y, x + w, y + h))
    cache.put(key, (pixels, metadata), w * h * 4 + len(metadata) * 2048)
