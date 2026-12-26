"""Static UGUI subset. No Unity imports or project code execution."""

import json
from time import perf_counter
from copy import deepcopy
from offline_branch import save_branch, static_branch
from hashlib import sha256
from atlas_quality import warning
from atlas_stages import control_kind, explain, finish_scene, start_layout
from atlas_devices import device_bounds, scaling
from layout_rules import apply as apply_layout
from offline_transform import IDENTITY, envelope, warp
from collections import defaultdict
from pathlib import Path

from PIL import Image, ImageChops

from offline_geometry import Layout, effective_visibility, measure_only, sorting_layers
from offline_blend import linear_project, over, check_contrast
from offline_effects import OUTLINE, SHADOW, effect_layers, rect_clip
from offline_controls import slider, tint, scrollbar, caption
from offline_assets import AssetIndex, documents, IMAGE_SUFFIXES
from offline_overrides import PROPERTIES, set_property
from offline_layout import (
    HORIZONTAL,
    VERTICAL,
    arrange,
    fit_group,
    aspect_box,
    merge_element,
)
from offline_sprite import sampled_texture, fill_image
from offline_measure import GroupMeasure, preferred_text as preferred_text
from offline_text import alignment, fit_text, paint_text

BUILTIN_UI = "0000000000000000f000000000000000"
IMAGE = "fe87c0e1cc204ed48ad3b37840f39efc"
SCALER = "0cd44c1031e13a943bb63640046fad76"


def _identity(*parts):
    return sha256(
        json.dumps(
            parts, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        ).encode()
    ).hexdigest()[:24]


def bounds(parent, rect, scale):
    # Bottom-left coordinates until the final rasterization step.
    result = []
    for axis, start, extent in zip("xy", parent[:2], parent[2:]):
        low = rect["m_AnchorMin"][axis]
        high = rect["m_AnchorMax"][axis]
        delta = rect["m_SizeDelta"][axis] * scale
        offset = rect["m_AnchoredPosition"][axis] * scale
        result.append(
            (
                start + extent * low + offset - delta * rect["m_Pivot"][axis],
                extent * (high - low) + delta,
            )
        )
    return (*[v[0] for v in result], *[v[1] for v in result])


def canvas_scale(c, w, h, device=None):
    return scaling(c, w, h, device=device)[0]


class Preview:
    def __init__(self, root: Path, prefab: Path, font=None, index=None):
        self.mounts = defaultdict(list)
        self.overrides = []
        self.font = font
        self.texts = {}
        self.index = index or AssetIndex(root)
        if self.index.root != root.resolve():
            raise ValueError("Asset index belongs to another project")
        self.rects, self.objects = {}, {}
        self.images = defaultdict(list)
        self.warnings = []
        self.scaler = {}
        self.bindings = defaultdict(list)
        self.groups, self.elements = {}, {}
        self.aspects = {}
        self.stencils = {}
        self.scrolls = {}
        self.scroll_axes = {}
        self.blocked = set()
        self.no_raycast = set()
        self.scroll_positions = {}
        self.controls = {}
        self.components = {}
        self.canvases = {}
        self.opacity = {}
        self.fitters, self.masks, self.repeaters = {}, {}, {}
        self.effects = defaultdict(list)
        self.project = root.resolve()
        self.linear = linear_project(self.project)
        wanted = set()
        scripts = []
        for key, (kind, data) in documents(prefab, self.index, self.warnings).items():
            if kind == "GameObject":
                self.objects[key] = data
            elif kind == "RectTransform":
                self.rects[key] = data
            elif kind == "MonoBehaviour" and data.get("m_Enabled", 1):
                self.components[key] = data
                scripts.append(data)
            elif kind == "Canvas":
                self.canvases[data["m_GameObject"]["fileID"]] = data
            elif kind == "CanvasGroup":
                if data.get("m_Enabled", 1):
                    if not data.get("m_BlocksRaycasts", 1):
                        self.no_raycast.add(data["m_GameObject"]["fileID"])
                    if not data.get("m_Interactable", 1):
                        self.blocked.add(data["m_GameObject"]["fileID"])
                    self.opacity[data["m_GameObject"]["fileID"]] = (
                        data.get("m_Alpha", 1),
                        bool(data.get("m_IgnoreParentGroups", 0)),
                    )
            elif kind != "CanvasRenderer":
                self.warnings.append(
                    warning("Not simulated: " + kind, "unsupported", component=kind)
                )
        roots = [r for r in self.rects.values() if not r["m_Father"]["fileID"]]
        if len(roots) != 1:
            raise ValueError("Expected one standalone RectTransform root")
        self.root = roots[0]
        for data in scripts:
            obj = data["m_GameObject"]["fileID"]
            script = data["m_Script"].get("guid")
            rule = self.index.rules.lookup(script)
            if rule:
                for rel in (rule["source"], *rule["dependencies"]):
                    self.index.dependencies.add(self.project / rel)
                if rule.get("note"):
                    self.warnings.append(rule["source"] + ": " + rule["note"])
                self.bindings[obj].append((data, rule))
                continue
            name = self.objects[obj]["m_Name"]
            if "m_AspectMode" in data:
                self.aspects[obj] = data
            elif script in (HORIZONTAL, VERTICAL) or "m_CellSize" in data:
                self.groups[obj] = data
            elif "m_Viewport" in data and "m_Content" in data:
                self.scrolls[obj] = data
                content = self.rects.get(data["m_Content"].get("fileID"))
                if content:
                    self.scroll_axes[content["m_GameObject"]["fileID"]] = tuple(
                        bool(data.get(field, 1))
                        for field in ("m_Horizontal", "m_Vertical")
                    )
            elif "m_FillRect" in data or "m_TargetGraphic" in data or "m_IsOn" in data:
                self.controls[obj] = data
            elif "m_VerticalFit" in data:
                self.fitters[obj] = data
            elif script == "3312d7739989d2b4e91e6319e9a96d76":
                self.masks[obj] = data
            elif script in (OUTLINE, SHADOW):
                self.effects[obj].append(data)
            elif "m_ShowMaskGraphic" in data:
                self.stencils[obj] = bool(data["m_ShowMaskGraphic"])
            elif "m_PreferredWidth" in data and "m_IgnoreLayout" in data:
                self.elements[obj] = merge_element(self.elements.get(obj, {}), data)
            elif (
                "m_text" in data
                and "m_fontSize" in data
                or "m_FontData" in data
                and "m_Text" in data
            ):
                data["_preview_style"] = (
                    self.index.text_style(data) if not self.font else {}
                )
                self.texts[obj] = data
            elif script == IMAGE or (
                "m_Color" in data
                and ("m_Sprite" in data or "m_Texture" in data and "m_UVRect" in data)
            ):
                self.images[obj].append(data)
                sprite = data.get("m_Sprite", data.get("m_Texture", {}))
                if sprite.get("guid") and sprite["guid"] != BUILTIN_UI:
                    wanted.add(sprite["guid"])
                material_ref = data.get("m_Material", {})
                if material_ref.get("fileID"):
                    material = self.index.material(material_ref)
                    data["_material"] = material
                    self.warnings.extend(
                        f"{name}: {note}" for note in material.warnings
                    )
                if data.get("m_Type", 0) not in (0, 1, 2, 3):
                    self.warnings.append(
                        warning(
                            f"{name}: approximate simple Image",
                            "approximation",
                            name,
                            "Image",
                        )
                    )
            elif script == SCALER and obj == self.root["m_GameObject"]["fileID"]:
                self.scaler = data
            else:
                candidate = self.index.rules.candidates.get(script)
                if candidate:
                    self.warnings.append(
                        warning(
                            f"{name}: review layout candidate {candidate}",
                            "layout-candidate",
                            name,
                            script,
                        )
                    )
                else:
                    self.warnings.append(
                        warning(
                            f"{name}: unhandled script {script}",
                            "script-unknown",
                            name,
                            script,
                        )
                    )
        self.paths = {guid: self.index.get(guid) for guid in wanted}

        for obj in self.controls:
            self.set_control(obj, {})

    def set_control(self, obj, fields):
        data = self.controls[obj]
        if "m_FillRect" in data:
            slider(data, self.rects, self.images, fields.get("value"))
        elif "m_HandleRect" in data and "m_Size" in data:
            scrollbar(data, self.rects, fields.get("value"))
        if "inputText" in fields and "m_TextComponent" not in data:
            raise ValueError("inputText requires an input field")
        caption(data, self.components, fields)
        if "m_IsOn" in data:
            check = self.components.get(
                data.get("graphic", data.get("m_Graphic", {})).get("fileID")
            )
            if check is not None:
                check["_visible"] = fields.get("isOn", data["m_IsOn"])
        target = self.components.get(data.get("m_TargetGraphic", {}).get("fileID"))
        state = fields.get(
            "state", "normal" if data.get("m_Interactable", 1) else "disabled"
        )
        if state not in ("normal", "highlighted", "pressed", "disabled", "selected"):
            raise ValueError("Unknown selectable state")
        data["_disabled"] = state == "disabled"
        if target is not None and data.get("m_Transition") == 1 and "m_Colors" in data:
            tint(data, target, state)
        elif (
            target is not None
            and data.get("m_Transition") == 2
            and "m_Sprite" in target
        ):
            original = target.setdefault("_base_sprite", target["m_Sprite"])
            replacement = data.get("m_SpriteState", {}).get(
                "m_" + state.capitalize() + "Sprite", {}
            )
            target["m_Sprite"] = replacement if replacement.get("fileID") else original
        elif "state" in fields:
            raise ValueError("Control does not support color tint")

    def locate(self, name):
        if "/" in name:
            rect = self.root
            parts = name.split("/")
            if parts[0] == self.objects[rect["m_GameObject"]["fileID"]]["m_Name"]:
                parts = parts[1:]
            for part in parts:
                children = [
                    self.rects[k["fileID"]]
                    for k in rect.get("m_Children") or []
                    if k["fileID"] in self.rects
                ]
                hits = [
                    child
                    for child in children
                    if self.objects[child["m_GameObject"]["fileID"]]["m_Name"] == part
                ]
                if len(hits) != 1:
                    raise ValueError("Expected one node at " + name)
                rect = hits[0]
            return rect["m_GameObject"]["fileID"]
        matches = [k for k, go in self.objects.items() if go["m_Name"] == name]
        if len(matches) != 1:
            raise ValueError(f"Expected one matching node: {name}")
        return matches[0]

    def project_asset(self, path):
        return path.is_file() and any(
            path.is_relative_to(self.project / folder)
            for folder in ("Assets", "Packages")
        )

    def image_override(self, obj, fields):
        path = (self.project / fields["image"]).resolve()
        if (
            not self.images.get(obj)
            or not self.project_asset(path)
            or path.suffix.lower() not in IMAGE_SUFFIXES
        ):
            raise ValueError(
                "Expected an image node and local texture under Assets or Packages"
            )
        self.index.dependencies.add(path)
        return path

    def configure(self, data):
        self.scene_context = data.get("sceneContext", {})
        if "layouts" in data:
            from offline_composition import set_layout

            for name, layout in data["layouts"].items():
                set_layout(self, self.locate(name), layout)
        if "composition" in data:
            from offline_composition import compose_tree

            compose_tree(self, data["composition"])
        if "overrides" in data:
            from offline_overrides import compile_rules

            self.overrides = compile_rules(self, data["overrides"])
        for name, fields in data.get("nodes", {}).items():
            if not isinstance(fields, dict):
                fields = {"text": fields}
            obj = self.locate(name)
            for prop in fields.keys() & PROPERTIES:
                set_property(self, obj, prop, fields[prop])
            if "scroll" in fields:
                scroll = self.scrolls[obj]
                content = self.rects[scroll["m_Content"]["fileID"]]
                xy = fields["scroll"]
                if len(xy) != 2 or not all(0 <= n <= 1 for n in xy):
                    raise ValueError("scroll requires [x,y] in 0..1")
                self.scroll_positions[content["m_GameObject"]["fileID"]] = (scroll, xy)
            if any(
                k in fields
                for k in ("state", "isOn", "value", "inputText", "interactable")
            ):
                self.set_control(obj, fields)
            if "groupAlpha" in fields or "ignoreParentGroups" in fields:
                alpha = float(
                    fields.get("groupAlpha", self.opacity.get(obj, (1, False))[0])
                )
                if not 0 <= alpha <= 1:
                    raise ValueError("groupAlpha must be between zero and one")
                self.opacity[obj] = (
                    alpha,
                    bool(
                        fields.get(
                            "ignoreParentGroups", self.opacity.get(obj, (1, False))[1]
                        )
                    ),
                )
            if "image" in fields:
                self.images[obj][0]["preview_image"] = self.image_override(obj, fields)
            if "text" in fields:
                if obj not in self.texts:
                    raise ValueError(f"Not a text node: {name}")
                self.texts[obj]["m_text"] = str(fields["text"])
        for spec in data.get("repeaters", []):
            obj = self.locate(spec["container"])
            if "layout" in spec:
                from offline_composition import set_layout

                set_layout(self, obj, spec["layout"])
            if obj not in self.groups:
                raise ValueError(
                    "Repeaters require a layout group or explicit layout axis"
                )
            template = (self.project / spec["template"]).resolve()
            if not self.project_asset(template) or template.suffix != ".prefab":
                raise ValueError("Template must be a Prefab under Assets or Packages")
            row = Preview(self.project, template, self.font, self.index)
            items = spec["items"]
            if not 0 < len(items) <= 200:
                raise ValueError("Expected 1 to 200 items")
            overrides = []
            for fields in items:
                values = {row.locate(name): value for name, value in fields.items()}
                for key, value in values.items():
                    if isinstance(value, dict) and "image" in value:
                        values[key] = row.image_override(key, value)
                    elif key not in row.texts:
                        raise ValueError(
                            "List fields require text or an image override"
                        )
                overrides.append(values)
            self.warnings.extend(row.warnings)
            self.repeaters[obj] = row, overrides

    def draw(
        self,
        w,
        h,
        fill=False,
        reference=None,
        match=0,
        background=None,
        device=None,
        geometry_only=False,
        trace=False,
    ):
        if self.overrides:
            from offline_overrides import for_frame

            frame = for_frame(self, w, h, device)
            rendered = frame.draw(
                w,
                h,
                fill,
                reference,
                match,
                background,
                device=device,
                geometry_only=geometry_only,
                trace=trace,
            )
            self.blend_seconds = frame.blend_seconds
            return rendered
        self.blend_seconds = 0.0
        from offline_composition import prepare

        instances_by_host = {}
        prepare(self, w, h, instances_by_host, device)
        views = (
            [self]
            + [v for entries in instances_by_host.values() for _, v in entries]
            + [row for row, _ in self.repeaters.values()]
        )
        canvases = [c for view in views for c in view.canvases.values()]
        layers = (
            sorting_layers(self.project, self.index)
            if any(c.get("m_SortingLayerID") for c in canvases)
            else {0: 0}
        )

        def canvas_order(c):
            return layers.get(
                c.get("m_SortingLayerID", 0) & 0xFFFFFFFF, layers[0]
            ), c.get("m_SortingOrder", 0)

        root_order = canvas_order(
            self.canvases.get(self.root["m_GameObject"]["fileID"], {})
        )
        has_lower = any(
            c.get("m_OverrideSorting") and canvas_order(c) < root_order
            for c in canvases
        )
        canvas = (
            None
            if geometry_only
            else Image.new("RGBA", (w, h), None if has_lower else background)
        )
        scale, scale_info = scaling(self.scaler, w, h, reference, match, device)
        bounds_info = device_bounds(device or {}, w, h)
        warnings, nodes = self.warnings.copy(), []

        owner = self
        draw_order = []
        pending = []
        queued_pixels = 0
        painted = []

        def composite(layer, x, y, clip, masks, maskable, order, text_node=None):
            nonlocal queued_pixels
            if order != root_order:
                queued_pixels += layer.width * layer.height
                if queued_pixels > 32000000:
                    raise ValueError("Canvas sorting exceeds layer budget")
                pending.append((order, layer, x, y, clip, masks, maskable, text_node))
                return
            blend(layer, x, y, clip, masks, maskable, text_node)

        def blend(layer, x, y, clip, masks, maskable, text_node):
            started = perf_counter()
            if not maskable:
                clip, masks = (0, 0, w, h), ()
            if masks:
                alpha = layer.getchannel("A")
                for mask, mx, my in masks:
                    alpha = ImageChops.multiply(
                        alpha,
                        mask.crop(
                            (
                                x - mx,
                                y - my,
                                x - mx + layer.width,
                                y - my + layer.height,
                            )
                        ),
                    )
                layer.putalpha(alpha)
            l, t, r, b = clip
            left, top, right, bottom = (
                max(l, x),
                max(t, y),
                min(r, x + layer.width),
                min(b, y + layer.height),
            )
            if right > left and bottom > top:
                painted.append((top, bottom))
                if text_node is not None:
                    check_contrast(
                        text_node,
                        canvas,
                        layer,
                        (left, top),
                        (left - x, top - y, right - x, bottom - y),
                        self.linear,
                        getattr(getattr(self.index, "policy", None), "contrast", 0),
                    )
                over(
                    canvas,
                    layer,
                    (left, top),
                    (left - x, top - y, right - x, bottom - y),
                    self.linear,
                )

            self.blend_seconds += perf_counter() - started

        measure = GroupMeasure(
            scale, instances_by_host, warnings, scale_info["referencePixelsPerUnit"]
        )

        def visit(
            self,
            rect,
            parent,
            prefix,
            assigned,
            clip,
            seen,
            values,
            masks,
            inherited,
            matrix,
            order,
            scroll=(False, False),
            blocked=(False, False),
            stencil_bounds=None,
            canvas_enabled=True,
            scope=(),
            replay=None,
        ):
            obj = rect["m_GameObject"]["fileID"]
            go = self.objects[obj]
            path = prefix + str(go["m_Name"])
            if obj in seen:
                reason = "cyclic" if path.startswith(seen[obj] + "/") else "duplicate"
                raise ValueError(
                    f"Duplicate or cyclic RectTransform: {seen[obj]} -> {path} ({reason}, fileID {obj})"
                )
            seen[obj] = path
            if not go.get("m_IsActive", 1) and (
                prefix or obj in getattr(self, "override_log", {})
            ):
                return
            if obj in self.canvases:
                component = self.canvases[obj]
                canvas_enabled = canvas_enabled and bool(component.get("m_Enabled", 1))
                if prefix and component.get("m_OverrideSorting"):
                    order = canvas_order(component)
                    masks = ()
                    stencil_bounds = None
                    clip = (0, 0, w, h)
                if (component.get("m_SortingLayerID", 0) & 0xFFFFFFFF) not in layers:
                    warnings.append(
                        path + ": custom sorting layer requires manual verification"
                    )
            bindings = self.bindings.get(obj)
            rule_log = [] if trace else None
            if trace:
                overrides = getattr(self, "override_log", {}).get(obj, [])
                history = start_layout(rect, parent, scale, overrides, bounds)
            rect = apply_layout(bindings, rect, (w, h), parent, scale, trace=rule_log)
            rot = rect.get("m_LocalRotation", {})
            if rot.get("x") or rot.get("y"):
                warnings.append(
                    warning(
                        path + ": perspective rotation not simulated",
                        "rotation-unsupported",
                        path,
                    )
                )
            box = assigned or (
                parent if fill and not prefix else bounds(parent, rect, scale)
            )
            if trace:
                history.append(dict(stage="rules", rect=bounds(parent, rect, scale)))
                source = (
                    "parentAllocation"
                    if assigned is not None
                    else "fillRoot"
                    if fill and not prefix
                    else "anchors"
                )
                history.append(dict(stage=source, rect=tuple(box)))
            if obj in self.aspects:
                box = aspect_box(self.aspects[obj], box, parent, rect["m_Pivot"])
                if trace:
                    history.append(dict(stage="aspect", rect=tuple(box)))
            if obj in self.texts:
                label = (
                    self.texts[obj]
                    if obj not in values
                    else dict(self.texts[obj], m_text=str(values[obj]))
                )
                box = fit_text(
                    label,
                    box,
                    rect["m_Pivot"],
                    self.fitters.get(obj, {}),
                    scale,
                    self.font,
                    warnings,
                    path,
                )

                if trace:
                    history.append(dict(stage="textFit", rect=tuple(box)))
            instances = instances_by_host.get((id(self), obj), ())
            rows = self.repeaters.get(obj)
            children = rect.get("m_Children") or []
            if obj in self.groups:
                entries, _ = measure.group(self, obj, rect, values, path, box[2])
                if rows:
                    row, items = rows
                box = fit_group(
                    self.groups[obj],
                    entries,
                    box,
                    rect["m_Pivot"],
                    self.fitters.get(obj, {}),
                    scale,
                )
                if trace:
                    history.append(dict(stage="groupFit", rect=tuple(box)))
            if rect["m_GameObject"] == self.root["m_GameObject"] and getattr(
                self, "fit_height", None
            ):
                height = measure.fit_height(self, path, box[2]) * scale
                box = list(box)
                box[1] += (box[3] - height) * rect["m_Pivot"]["y"]
                box[3] = height
                if trace:
                    history.append(dict(stage="fitHeight", rect=tuple(box)))
            if obj in self.scroll_positions:
                scroll_rect, xy = self.scroll_positions[obj]
                box = list(box)
                for axis, field in enumerate(("m_Horizontal", "m_Vertical")):
                    if scroll_rect.get(field, 1) and box[axis + 2] > parent[axis + 2]:
                        box[axis] = (
                            parent[axis] - (box[axis + 2] - parent[axis + 2]) * xy[axis]
                        )
                if trace:
                    history.append(dict(stage="scroll", rect=tuple(box)))
            rect = apply_layout(
                bindings, rect, (w, h), parent, scale, box, trace=rule_log
            )
            height = box[3]
            layout = Layout.resolve(matrix, rect, box, h)
            left, top, rw, rh = layout.local
            matrix = layout.matrix
            region = list(layout.pixels)
            node = dict(
                path=path,
                fileID=str(obj),
                rect=region,
                stableId=_identity(scope, go.get("_origin", str(obj))),
                sourceId=go.get("_origin", str(obj)),
            )
            if getattr(self, "item_key", None) is not None:
                node["itemKey"] = self.item_key
            if trace:
                node["trace"] = layout.trace(rect, parent, assigned, (w, h))
                node["trace"]["rules"] = rule_log
                node["trace"]["overrides"] = overrides
                node["trace"]["causes"] = explain(history, layout)
            if obj in self.controls:
                node["controlKind"] = control_kind(self.controls[obj])
            nodes.append(node)
            draw_order.append((order, node))
            if obj in self.canvases:
                node.update(
                    canvasEnabled=canvas_enabled,
                    sortingLayer=order[0],
                    sortingOrder=order[1],
                )
            if not prefix:
                node.update(bounds_info, canvasScale=scale, scaleInfo=scale_info)
                if geometry_only:
                    node["pixelChecks"] = "pending"
            if obj in self.scroll_axes:
                scroll = tuple(a or b for a, b in zip(scroll, self.scroll_axes[obj]))
            if any(scroll):
                node["scrollAxes"] = scroll
            if obj in self.groups:
                group = self.groups[obj]
                node["layout"] = (
                    "grid"
                    if "m_CellSize" in group
                    else (
                        "horizontal"
                        if group.get("m_Script", {}).get("guid") == HORIZONTAL
                        else "vertical"
                    )
                )
            graphics = []
            if obj in self.texts or self.images.get(obj):
                node["graphic"] = "text" if obj in self.texts else "image"
                graphics = [self.texts[obj]] if obj in self.texts else self.images[obj]
                if (
                    node["graphic"] == "image"
                    and not children
                    and not instances
                    and not rows
                    and obj not in self.controls
                    and all(not g.get("m_RaycastTarget", 1) for g in graphics)
                ):
                    node["passiveLeaf"] = True
                    if self.elements.get(obj, {}).get("m_IgnoreLayout"):
                        node["ignoreLayout"] = True
                    if any("m_Texture" in g for g in graphics):
                        node["rawImage"] = True
                if all(g.get("m_Maskable", 1) for g in graphics) and (
                    masks or stencil_bounds or tuple(clip) != (0, 0, w, h)
                ):
                    node["masked"] = True
                    node["clip"] = list(clip)
                    if stencil_bounds:
                        node["clip"] = [
                            op(a, b)
                            for op, a, b in zip(
                                (max, max, min, min), clip, stencil_bounds
                            )
                        ]
            if matrix[0] * matrix[4] == matrix[1] * matrix[3]:
                return
            if obj in self.texts:
                content = str(label.get("m_text", label.get("m_Text", "")) or "")
                node.update(
                    textHash=_identity(content),
                    textLength=len(content),
                    textLines=[
                        len(line)
                        for line in content.replace("\r\n", "\n")
                        .replace("\r", "\n")
                        .split("\n")
                    ],
                )
                node["requestedFontSize"] = label.get(
                    "m_fontSize", label.get("m_FontData", {}).get("m_FontSize", 14)
                )
                ax, ay = alignment(label)
                nodes[-1]["alignment"] = [
                    ("left", "center", "right")[round(ax * 2)],
                    ("top", "middle", "bottom")[min(2, round(ay * 2))],
                ]
            group_alpha, ignore = self.opacity.get(obj, (1, False))
            alpha = group_alpha if ignore else inherited * group_alpha
            blocked = (
                (blocked[0] and not ignore) or obj in self.blocked,
                (blocked[1] and not ignore) or obj in self.no_raycast,
            )
            visibility = effective_visibility(
                graphics,
                node.get("clip", (0, 0, w, h)),
                region,
                alpha,
                not self.elements.get(obj, {}).get("m_IgnoreLayout"),
                canvas_enabled and self.stencils.get(obj, True),
                not blocked[0],
                canvas_enabled and not blocked[1],
                self.controls.get(obj),
            )
            node.update(
                visibility.fields(),
                alpha=alpha,
                blocksRaycasts=not blocked[1],
                interactable=not blocked[0],
            )
            if graphics and not visibility.drawn:
                node["hidden"] = True
            if node.get("graphic") == "image":
                graphic = graphics[0]
                resource = graphic.get("m_Sprite", graphic.get("m_Texture", {}))
                override = values.get(obj, graphic.get("preview_image"))
                node["sourceHash"] = _identity(
                    resource,
                    override.relative_to(self.project).as_posix()
                    if isinstance(override, Path)
                    else None,
                )
                aliases = getattr(getattr(self.index, "policy", None), "aliases", {})
                if resource.get("guid") in aliases:
                    node["substitution"] = True
            branch_key = None
            branch_opaque = False
            branch_start = len(nodes) - 1
            clean = len(warnings)
            if (
                replay is None
                and 0 < len(children) <= 8
                and graphics
                and not geometry_only
                and canvas_enabled
                and 0 < rw * rh <= 65536
                and not masks
                and not stencil_bounds
                and matrix == IDENTITY
                and order == root_order
                and alpha == 1
                and tuple(clip) == (0, 0, w, h)
                and left >= 0
                and top >= 0
                and left + rw <= w
                and top + rh <= h
                and self.index.branches.enabled
            ):
                branch_key = static_branch(
                    self,
                    rect,
                    children,
                    values,
                    instances_by_host,
                    (tuple(box), w, h, scale, scale_info["referencePixelsPerUnit"]),
                )
                if branch_key:
                    cached = self.index.branches.get(branch_key)
                    if cached:
                        pixels, metadata = cached
                        start = perf_counter()
                        canvas.paste(pixels, (left, top))
                        painted.append((top, top + rh))
                        # Timing belongs to the frame owner even for a mounted view.
                        owner.blend_seconds += perf_counter() - start
                        replay = iter(deepcopy(metadata))
            if replay is not None:
                node.update(next(replay))
            stencil = None

            def emit(layer, x, y, graphic):
                nonlocal stencil, branch_opaque
                if matrix != IDENTITY:
                    bounds = (
                        region
                        if (x, y, *layer.size) == layout.local
                        else envelope(matrix, x, y, *layer.size)
                    )
                    layer = warp(layer, matrix, x, y, bounds)
                    if layer is None:
                        return
                    x, y = bounds[:2]
                if not graphic.get("_visible", True):
                    return
                if "_tint" in graphic:
                    rgba = tuple(
                        min(255, round(graphic["_tint"][k] * 255)) for k in "rgba"
                    )
                    layer = ImageChops.multiply(
                        layer, Image.new("RGBA", layer.size, rgba)
                    )
                if alpha != 1:
                    layer.putalpha(layer.getchannel("A").point(lambda a: a * alpha))
                if node.get("graphic") == "image":
                    channel = layer.getchannel("A")
                    if branch_key:
                        branch_opaque = channel.getextrema() == (255, 255)
                    node["alphaGrid"] = list(
                        channel.resize((8, 8), Image.Resampling.BOX).tobytes()
                    )
                    node["alphaRect"] = [x, y, *layer.size]
                    node["alphaCoverage"] = round(
                        channel.resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
                        / 255,
                        4,
                    )
                if obj in self.stencils:
                    # UGUI tests non-zero alpha before writing its stencil.
                    stencil = layer.getchannel("A").point([0] + [255] * 255), x, y
                    node.update(stencil="binary", showMaskGraphic=self.stencils[obj])
                    if not self.stencils[obj]:
                        return
                if self.effects.get(obj):
                    for shadow, dx, dy in effect_layers(
                        layer,
                        self.effects[obj],
                        scale,
                        (matrix[0], matrix[1], matrix[3], matrix[4]),
                        graphic.get("m_fontColor", graphic.get("m_Color", {})).get(
                            "a", 1
                        )
                        * graphic.get("_tint", {}).get("a", 1),
                        alpha,
                    ):
                        composite(
                            shadow,
                            x + dx,
                            y + dy,
                            clip,
                            masks,
                            graphic.get("m_Maskable", 1),
                            order,
                        )
                composite(
                    layer,
                    x,
                    y,
                    clip,
                    masks,
                    graphic.get("m_Maskable", 1),
                    order,
                    node if node.get("graphic") == "text" else None,
                )

            for graphic in (
                ()
                if geometry_only or not canvas_enabled or replay is not None
                else self.images[obj]
            ):
                if not graphic.get("_visible", True) or min(rw, rh) <= 0:
                    continue
                if rw * rh > 32000000:
                    raise ValueError("Image exceeds pixel budget")

                window = None
                if (
                    "m_Texture" in graphic
                    and "m_Sprite" not in graphic
                    and "m_UVRect" in graphic
                    and matrix == IDENTITY
                    and obj not in self.stencils
                    and not self.effects.get(obj)
                    and not graphic.get("_material")
                    and not graphic.get("m_Type")
                ):
                    l, t, r, b = (
                        max(0, -left),
                        max(0, -top),
                        min(rw, w - left),
                        min(rh, h - top),
                    )
                    if r > l and b > t and (r - l) * (b - t) < rw * rh:
                        window = (l, t, r, b)

                def sample(source):
                    pixels = sampled_texture(
                        self.index,
                        source,
                        (rw, rh),
                        graphic,
                        scale,
                        warnings,
                        path,
                        rect["m_Pivot"],
                        scale_info["referencePixelsPerUnit"],
                        window,
                    )
                    if window and pixels.size == (rw, rh):
                        pixels = pixels.crop(window)
                    return pixels

                ref = graphic.get("m_Sprite", graphic.get("m_Texture", {}))
                color = tuple(
                    max(0, min(255, round(graphic["m_Color"][c] * 255))) for c in "rgba"
                )

                def unresolved():
                    visible = node["visibleRect"]
                    node["unknownTextureArea"] = visible[2] * visible[3]

                def tinted(asset):
                    pixels = sample(asset)
                    info = getattr(self.index, "texture_info", {}).get(asset, {})
                    if info:
                        node["texture"] = info
                    if info.get("unresolved"):
                        unresolved()
                    elif (
                        "sourceSize" in info
                        and info.get("geometry") != "rectangle approximation"
                        and "m_Sprite" in graphic
                        and ref.get("fileID", 0) in (0, 21300000)
                        and not graphic.get("m_Type")
                        and not graphic.get("m_PreserveAspect")
                        and obj not in self.stencils
                        and not matrix[1]
                        and not matrix[3]
                    ):
                        node["sourceSize"] = info["sourceSize"]
                    if color == (255, 255, 255, 255):
                        return pixels
                    return ImageChops.multiply(
                        pixels, Image.new("RGBA", pixels.size, color)
                    )

                layer = None
                replacement = values.get(obj, graphic.get("preview_image"))
                if isinstance(replacement, Path):
                    layer = tinted(replacement)
                elif (
                    ref.get("guid") == BUILTIN_UI
                    and ref.get("fileID") == 10917
                    and obj in self.stencils
                ):
                    warnings.append(
                        path + ": approximated built-in viewport sprite as a rectangle"
                    )
                elif ref.get("fileID"):
                    png = (
                        self.paths.get(ref.get("guid")) or self.index.get(ref["guid"])
                        if ref.get("guid") and ref["guid"] != BUILTIN_UI
                        else None
                    )
                    if not png:
                        unresolved()
                        warnings.append(
                            warning(
                                path + ": missing or multi-sprite texture",
                                "texture-unresolved",
                                path,
                            )
                        )
                        continue
                    layer = tinted(png)
                material = graphic.get("_material")
                if material:
                    if (
                        not ref.get("fileID")
                        and not isinstance(replacement, Path)
                        and material.main
                    ):
                        layer = tinted(material.main)
                if layer is None:
                    layer = Image.new("RGBA", (rw, rh), color)
                if material:
                    layer = material.apply(layer)
                if graphic.get("m_Type") == 3:
                    layer = fill_image(layer, graphic)
                if window and layer.size != (rw, rh):
                    emit(layer, left + window[0], top + window[1], graphic)
                else:
                    emit(layer, left, top, graphic)
            if (
                canvas_enabled
                and obj in self.texts
                and label.get("_visible", True)
                and min(rw, rh) > 0
            ):
                if geometry_only:
                    measure_only(
                        label,
                        (rw, rh),
                        scale,
                        self.font,
                        warnings,
                        path,
                        node,
                        height,
                        box[2],
                    )
                else:
                    if rw * rh > 32000000:
                        raise ValueError("Text exceeds pixel budget")
                    layer, dx, dy = paint_text(
                        label,
                        (rw, rh),
                        scale,
                        self.font,
                        warnings,
                        path,
                        positioned=True,
                        diagnostics=node,
                        layout_height=height,
                        layout_width=box[2],
                    )
                    ink = layer.getchannel("A").getbbox()
                    node["inkRect"] = None
                    if ink:
                        l, t, r, b = ink
                        node["inkRect"] = envelope(
                            matrix, left + dx + l, top + dy + t, r - l, b - t
                        )
                    emit(layer, left + dx, top + dy, label)
            if geometry_only and obj in self.stencils and graphics:
                x, y, a, b = region
                l, t, r, end = stencil_bounds or (0, 0, w, h)
                stencil_bounds = (max(x, l), max(y, t), min(x + a, r), min(y + b, end))
                node["stencilEstimate"] = True
            elif stencil is not None:
                masks = (*masks, stencil)
                mask, mx, my = stencil
                l, t, r, b = mask.getbbox() or (0, 0, 0, 0)
                extents = (mx + l, my + t, mx + r, my + b)
                stencil_bounds = (
                    extents
                    if stencil_bounds is None
                    else tuple(
                        op(a, b)
                        for op, a, b in zip(
                            (max, max, min, min), extents, stencil_bounds
                        )
                    )
                )
            elif obj in self.stencils:
                warnings.append(
                    warning(
                        path + ": no drawable Mask graphic",
                        "mask-unresolved",
                        path,
                        "Mask",
                    )
                )
            if obj in self.masks:
                mask_data = self.masks[obj]
                if geometry_only:
                    mask_data = dict(mask_data, m_Softness={})
                clip, fade = rect_clip(region, clip, mask_data, scale)
                if fade is not None:
                    masks = (*masks, fade)
            positions = {}
            if obj in self.groups:
                allocations = {} if trace else None
                positions = arrange(self.groups[obj], entries, box, scale, allocations)
                if trace:
                    node["trace"]["allocations"] = {
                        str(k): v for k, v in allocations.items()
                    }
            for child in children:
                target = self.rects.get(child["fileID"])
                if target:
                    visit(
                        self,
                        target,
                        box,
                        path + "/",
                        positions.get(target["m_GameObject"]["fileID"]),
                        clip,
                        seen,
                        values,
                        masks,
                        alpha,
                        matrix,
                        order,
                        scroll,
                        blocked,
                        stencil_bounds,
                        canvas_enabled,
                        scope,
                        replay,
                    )
                else:
                    warnings.append(
                        warning(path + ": unresolved child", "child-missing", path)
                    )

            if (
                branch_key
                and branch_opaque
                and len(warnings) == clean
                and len(nodes) - branch_start == len(children) + 1
            ):
                save_branch(
                    self.index.branches,
                    branch_key,
                    canvas,
                    nodes[branch_start:],
                    region,
                )

            if rows:
                for i, override in enumerate(items):
                    visit(
                        row,
                        row.root,
                        box,
                        f"{path}/[{i}]/",
                        positions.get(str(i)),
                        clip,
                        {},
                        override,
                        masks,
                        alpha,
                        matrix,
                        order,
                        scroll,
                        blocked,
                        stencil_bounds,
                        canvas_enabled,
                        (node["stableId"], "repeater", i),
                    )

            for slot, instance in instances:
                visit(
                    instance,
                    instance.root,
                    box,
                    f"{path}/{slot}/",
                    positions.get(slot),
                    clip,
                    {},
                    {},
                    masks,
                    alpha,
                    matrix,
                    order,
                    scroll,
                    blocked,
                    stencil_bounds,
                    canvas_enabled,
                    (node["stableId"], "key", instance.item_key)
                    if instance.item_key is not None
                    else (node["stableId"], "slot", slot),
                )

        visit(
            self,
            self.root,
            (0, 0, w, h),
            "",
            None,
            (0, 0, w, h),
            {},
            {},
            (),
            1,
            IDENTITY,
            root_order,
        )
        for rank, (_, node) in enumerate(sorted(draw_order, key=lambda item: item[0])):
            node["drawOrder"] = rank
        if (
            trace
            or bounds_info.get("occlusions")
            or getattr(self, "scene_context", None)
        ):
            finish_scene(nodes, getattr(self, "scene_context", {}), trace)
        warnings.extend(getattr(self.index, "warnings", []))
        if geometry_only:
            return None, list(dict.fromkeys(warnings)), nodes
        if pending:
            pending.sort(key=lambda job: job[0])
            if pending[0][0] < root_order:
                foreground = canvas
                canvas = Image.new("RGBA", (w, h), background)
                for job in pending:
                    if job[0] < root_order:
                        blend(*job[1:])
                started = perf_counter()
                over(canvas, foreground, (0, 0), (0, 0, w, h), self.linear)
                self.blend_seconds += perf_counter() - started
            for job in pending:
                if job[0] > root_order:
                    blend(*job[1:])
        if has_lower and background and not any(job[0] < root_order for job in pending):
            fg = canvas
            canvas = Image.new("RGBA", (w, h), background)
            started = perf_counter()
            over(canvas, fg, (0, 0), (0, 0, w, h), self.linear)
            self.blend_seconds += perf_counter() - started
        from atlas_png import track

        track(canvas, background, painted)
        check = canvas
        if background and painted:
            top = min(item[0] for item in painted)
            bottom = max(item[1] for item in painted)
            if (bottom - top) * 2 < h:
                check = canvas.crop((0, top, w, bottom))
        if (
            not painted
            or (
                background
                and all(
                    pair == (color, color)
                    for pair, color in zip(check.getextrema(), background)
                )
            )
            or (not background or (len(background) == 4 and not background[3]))
            and not check.getbbox()
        ):
            raise ValueError(
                "No visible supported graphics. " + "; ".join(warnings[:4])
            )
        return canvas, list(dict.fromkeys(warnings)), nodes
