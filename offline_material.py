"""Resolve common UI material properties without loading or running shaders."""

from dataclasses import dataclass

import yaml
from PIL import Image, ImageChops

from offline_assets import HEADER, IMAGE_SUFFIXES, LOADER
from offline_sprite import raw_import, sample_uv


@dataclass(frozen=True)
class Material:
    tint: tuple = (255, 255, 255, 255)
    main: object = None
    mask: object = None
    warnings: tuple = ()

    main_uv: tuple = (0, 0, 1, 1)
    mask_uv: tuple = (0, 0, 1, 1)
    platform: str = "DefaultTexturePlatform"

    def apply(self, layer):
        if self.main_uv != (0, 0, 1, 1):
            layer = transformed(
                layer, layer.size, self.main_uv, self.main, self.platform
            )
        if self.tint != (255, 255, 255, 255):
            layer = ImageChops.multiply(layer, Image.new("RGBA", layer.size, self.tint))
        if self.mask:
            with Image.open(self.mask) as source:
                if source.width * source.height > 32000000:
                    raise ValueError("Mask texture exceeds pixel budget")
                alpha = transformed(
                    source.convert("RGBA"),
                    layer.size,
                    self.mask_uv,
                    self.mask,
                    self.platform,
                    import_limit=True,
                ).getchannel("A")
            layer.putalpha(ImageChops.multiply(layer.getchannel("A"), alpha))
        return layer


def transformed(image, size, uv, source, platform, import_limit=False):
    info = {}
    mode = Image.Resampling.BILINEAR
    if source:
        imported, mode = raw_import(image, source, platform, info)
        if import_limit:
            image = imported
    if uv == (0, 0, 1, 1):
        return image.resize(size, mode)
    rect = dict(zip(("x", "y", "width", "height"), uv))
    return sample_uv(image, size, rect, info.get("wrap", (0, 0)), mode)


def read_material(index, ref):
    path = index.get(ref.get("guid")) if ref.get("guid") else None
    if not path or path.suffix.lower() != ".mat":
        return Material(warnings=("Unresolved UI material",))
    if path.stat().st_size > 8_000_000:
        return Material(warnings=("Oversized UI material",))
    try:
        parts = HEADER.split(path.read_text("utf-8-sig"))
        for i in range(1, len(parts), 3):
            if int(parts[i]) == ref["fileID"]:
                mat = yaml.load(parts[i + 2], Loader=LOADER).get("Material")
                if mat:
                    return properties(index, mat)
    except (
        UnicodeError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        yaml.YAMLError,
    ):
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
        if not texture or texture.suffix.lower() not in IMAGE_SUFFIXES:
            notes.append("Missing material texture " + key)
            return None
        return texture

    def uv(key):
        binding = maps.get(key, {})
        offset = binding.get("m_Offset", {})
        scale = binding.get("m_Scale", {})
        return (
            offset.get("x", 0),
            offset.get("y", 0),
            scale.get("x", 1),
            scale.get("y", 1),
        )

    unsupported = sorted(
        (set(maps) - {"_MainTex", "_MaskTex"})
        | (set(colors) - {"_Color"})
        | {
            k
            for group in ("m_Floats", "m_Ints")
            for item in saved.get(group) or []
            for k in item
        }
    )
    if unsupported:
        notes.append("Ignored material parameters: " + ", ".join(unsupported[:32]))
    if mat.get("m_Shader", {}).get("guid"):
        notes.append("Shader not executed; sampling declared UI properties only")
    main, mask = resolve("_MainTex"), resolve("_MaskTex")
    notes.append("Approximate UI material: standard texture and tint properties only")
    return Material(
        tint,
        main,
        mask,
        tuple(notes),
        uv("_MainTex"),
        uv("_MaskTex"),
        getattr(index, "platform", "DefaultTexturePlatform"),
    )
