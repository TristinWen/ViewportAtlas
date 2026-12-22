"""Resolve common UI material properties without loading or running shaders."""

from dataclasses import dataclass

import yaml
from PIL import Image, ImageChops

from offline_assets import HEADER, LOADER


@dataclass(frozen=True)
class Material:
    tint: tuple = (255, 255, 255, 255)
    main: object = None
    mask: object = None
    warnings: tuple = ()

    def apply(self, layer):
        if self.tint != (255, 255, 255, 255):
            layer = ImageChops.multiply(layer, Image.new("RGBA", layer.size, self.tint))
        if self.mask:
            with Image.open(self.mask) as source:
                if source.width * source.height > 32000000:
                    raise ValueError("Mask texture exceeds pixel budget")
                alpha = (
                    source.convert("RGBA")
                    .getchannel("A")
                    .resize(layer.size, Image.Resampling.BILINEAR)
                )
            layer.putalpha(ImageChops.multiply(layer.getchannel("A"), alpha))
        return layer


def read_material(index, ref):
    path = index.get(ref.get("guid")) if ref.get("guid") else None
    if not path or path.suffix.lower() != ".mat":
        return Material(warnings=("Unresolved UI material",))
    try:
        parts = HEADER.split(path.read_text("utf-8-sig"))
        for i in range(1, len(parts), 3):
            if int(parts[i]) == ref["fileID"]:
                mat = yaml.load(parts[i + 2], Loader=LOADER).get("Material")
                if mat:
                    return properties(index, mat)
    except (UnicodeError, yaml.YAMLError):
        pass
    return Material(warnings=("Unsupported material serialization",))


def properties(index, mat):
    saved = mat.get("m_SavedProperties", {})
    maps = {k: v for item in saved.get("m_TexEnvs") or [] for k, v in item.items()}
    colors = {k: v for item in saved.get("m_Colors") or [] for k, v in item.items()}
    color = colors.get("_Color", {})
    tint = tuple(max(0, min(255, round(color.get(c, 1) * 255))) for c in "rgba")
    notes = []

    def resolve(key):
        binding = maps.get(key, {})
        ref = binding.get("m_Texture", {})
        if not ref.get("fileID"):
            return None
        texture = index.get(ref.get("guid")) if ref.get("guid") else None
        if not texture or texture.suffix.lower() not in (".png", ".jpg", ".jpeg"):
            notes.append("Missing material texture " + key)
            return None
        if binding.get("m_Scale", {"x": 1, "y": 1}) != {"x": 1, "y": 1} or any(
            binding.get("m_Offset", {}).values()
        ):
            notes.append(key + " tiling and offset ignored")
        return texture

    main, mask = resolve("_MainTex"), resolve("_MaskTex")
    notes.append("Approximate UI material: standard texture and tint properties only")
    return Material(tint, main, mask, tuple(notes))
