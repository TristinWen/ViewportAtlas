"""Read-only, request-scoped Unity asset lookup and prefab expansion."""

import re
from pathlib import Path

import yaml

HEADER = re.compile(r"^--- !u!\d+ &(-?\d+)( stripped)?[ \t\r]*$", re.MULTILINE)
LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


class AssetIndex:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.paths = {}
        self.styles = {}
        self.atlases = {}
        self.materials = {}
        self.remaining = self._scan()

    def _scan(self):
        for base in (self.root / "Assets", self.root / "Packages"):
            for meta in base.rglob("*.meta"):
                if not meta.name.lower().endswith(
                    (
                        ".prefab.meta",
                        ".png.meta",
                        ".jpg.meta",
                        ".jpeg.meta",
                        ".asset.meta",
                        ".ttf.meta",
                        ".otf.meta",
                        ".mat.meta",
                    )
                ):
                    continue
                if not meta.resolve().is_relative_to(self.root):
                    continue
                asset = meta.with_suffix("").resolve()
                if not asset.is_relative_to(self.root) or not asset.is_file():
                    continue
                with meta.open("rb") as stream:
                    match = re.search(rb"(?m)^guid: ([a-f0-9]{32})", stream.read(512))
                if match:
                    guid = match[1].decode()
                    self.paths[guid] = asset
                    yield guid

    def material(self, ref):
        key = ref.get("guid"), ref["fileID"]
        if key not in self.materials:
            from offline_material import read_material

            self.materials[key] = read_material(self, ref)
        return self.materials[key]

    def text_style(self, data):
        guid = data.get("m_fontAsset", {}).get("guid")
        if not guid:
            legacy = data.get("m_FontData", {}).get("m_Font", {}).get("guid")
            font = self.get(legacy) if legacy else None
            return (
                {"font": str(font)}
                if font and font.suffix.lower() in (".ttf", ".otf")
                else {}
            )
        material = data.get("m_sharedMaterial", {}).get("guid", guid)
        key = guid, material
        if key not in self.styles:
            from offline_text import resolve_style

            from offline_atlas import load_atlas

            style = resolve_style(self, guid, material)
            if guid not in self.atlases:
                path = self.get(guid)
                self.atlases[guid] = None
                if path and path.suffix == ".asset":
                    try:
                        self.atlases[guid] = load_atlas(path)
                    except (
                        KeyError,
                        ValueError,
                        TypeError,
                        ZeroDivisionError,
                        yaml.YAMLError,
                    ):
                        pass
            if self.atlases[guid]:
                style.update(
                    atlas=self.atlases[guid], baseline=self.atlases[guid].baseline
                )
            self.styles[key] = style
        return self.styles[key]

    def get(self, guid):
        if guid not in self.paths:
            for current in self.remaining:
                if current == guid:
                    break
        return self.paths.get(guid)


def apply_override(data, patch):
    fields = patch["propertyPath"].split(".")
    for field in fields[:-1]:
        data = data.get(field)
        if not isinstance(data, dict):
            return False
    key = fields[-1]
    if key not in data:
        return False
    value = patch.get("value")
    previous = data[key]
    if isinstance(previous, dict):
        if "fileID" not in previous:
            return False
        value = patch.get("objectReference", {"fileID": 0})
    elif isinstance(previous, str):
        value = "" if value is None else str(value)
    elif isinstance(previous, (float, int)):
        try:
            value = float(value)
        except (TypeError, ValueError):
            return False
        if value.is_integer():
            value = int(value)
    data[key] = value
    return True


def documents(path, index, warnings, chain=(), budget=None):
    path = path.resolve()
    if path in chain or len(chain) >= 16:
        raise ValueError("Cyclic or excessively deep prefab hierarchy")
    if budget is None:
        budget = [50000]
    parts = HEADER.split(path.read_text(encoding="utf-8-sig"))
    plain, instances, aliases = {}, {}, {}
    for i in range(1, len(parts), 3):
        budget[0] -= 1
        if budget[0] < 0:
            raise ValueError("Prefab expansion exceeds object budget")
        key = int(parts[i])
        ((kind, data),) = yaml.load(parts[i + 2], Loader=LOADER).items()
        if parts[i + 1]:
            aliases.setdefault(data["m_PrefabInstance"]["fileID"], {})[
                data["m_CorrespondingSourceObject"]["fileID"]
            ] = key
        elif kind == "PrefabInstance":
            instances[key] = data
        else:
            plain[key] = (kind, data)
    for instance, spec in instances.items():
        src = index.get(spec["m_SourcePrefab"].get("guid"))
        if not src or src.suffix != ".prefab":
            warnings.append(f"Unresolved prefab instance {instance}")
            continue
        children = documents(src, index, warnings, chain + (path,), budget)
        changes = spec["m_Modification"]
        if any(
            changes.get(k)
            for k in (
                "m_AddedComponents",
                "m_RemovedComponents",
                "m_AddedGameObjects",
                "m_RemovedGameObjects",
            )
        ):
            warnings.append(f"{src.name}: structural overrides not simulated")
        for patch in changes.get("m_Modifications") or []:
            target = children.get(patch["target"]["fileID"])
            if not target or not apply_override(target[1], patch):
                warnings.append(f"{src.name}: ignored override {patch['propertyPath']}")
        mapping = {
            key: aliases.get(instance, {}).get(key, f"{instance}/{key}")
            for key in children
        }
        for key, (kind, data) in children.items():
            # Only rewrite internal hierarchy links. Sprite and script IDs are external.
            for field in (
                "m_FillRect",
                "m_HandleRect",
                "m_TargetGraphic",
                "m_CaptionText",
                "m_CaptionImage",
                "m_TextComponent",
                "m_Placeholder",
                "graphic",
                "m_Graphic",
                "m_Content",
                "m_Viewport",
            ):
                link = data.get(field)
                if (
                    isinstance(link, dict)
                    and "guid" not in link
                    and link.get("fileID") in mapping
                ):
                    link["fileID"] = mapping[link["fileID"]]
            for field in ("m_GameObject", "m_Father"):
                if field in data:
                    old = data[field]["fileID"]
                    if old:
                        data[field]["fileID"] = mapping.get(old, f"{instance}/{old}")
                    elif field == "m_Father":
                        data[field]["fileID"] = changes["m_TransformParent"]["fileID"]
            if kind == "RectTransform":
                for child in data.get("m_Children") or []:
                    old = child["fileID"]
                    child["fileID"] = mapping.get(old, f"{instance}/{old}")
            plain[mapping[key]] = (kind, data)
    return plain
