"""Texture sampling for simple sprites, 9-slice borders and RawImage."""

import re
from PIL import Image


def cuts(length, a, b, scale):
    factor = min(scale, length / (a + b)) if a + b else scale
    return [0, round(a * factor), length - round(b * factor), length]


def sliced(src, size, border, scale, center, tiled=False):
    l, b, r, t = border
    dest = Image.new("RGBA", size)
    sx, sy = cuts(src.width, l, r, 1), cuts(src.height, t, b, 1)
    dx, dy = cuts(size[0], l, r, scale), cuts(size[1], t, b, scale)
    for x in range(3):
        for y in range(3):
            if not center and x == y == 1:
                continue
            patch = dx[x + 1] - dx[x], dy[y + 1] - dy[y]
            if min(patch) > 0:
                # A zero-width UV strip samples the shared seam in Unity.
                u, v = min(sx[x], src.width - 1), min(sy[y], src.height - 1)
                piece = src.crop((u, v, max(u + 1, sx[x + 1]), max(v + 1, sy[y + 1])))
                if tiled and (x == 1 or y == 1):
                    uv = dict(
                        x=0,
                        y=0,
                        width=patch[0] / max(1, piece.width * scale) if x == 1 else 1,
                        height=patch[1] / max(1, piece.height * scale) if y == 1 else 1,
                    )
                    tile = sample_uv(piece, patch, uv)
                else:
                    tile = piece.resize(patch)
                dest.paste(tile, (dx[x], dy[y]))
    return dest


def sampled_texture(index, png, size, data, scale, warnings, path, pivot, ppu):
    """Cache pre-tint raster samples per request. Callers may mutate returned layers."""
    limit = 48 * 1024 * 1024
    cost = size[0] * size[1] * 4

    def render():
        return texture(png, size, data, scale, warnings, path, pivot, ppu)

    if cost > limit // 2:
        return render()
    key = (
        png,
        size,
        data.get("m_Type", 0),
        data.get("m_Sprite", {}).get("fileID", 0),
        "m_Texture" in data,
        tuple(sorted(data.get("m_UVRect", {}).items())),
        data.get("m_PixelsPerUnitMultiplier", 1),
        data.get("m_FillCenter", 1),
        data.get("m_PreserveAspect", 0),
        pivot["x"],
        pivot["y"],
        scale,
        ppu,
    )
    if key in index.samples:
        index.samples.move_to_end(key)
        return index.samples[key].copy()
    count = len(warnings)
    image = render()
    if len(warnings) == count:
        while index.samples and (
            index.sample_bytes + cost > limit or len(index.samples) >= 512
        ):
            _, old = index.samples.popitem(last=False)
            index.sample_bytes -= old.width * old.height * 4
        index.samples[key] = image.copy()
        index.sample_bytes += cost
    return image


def raw_import(src, png):
    """Honor DefaultTexturePlatform limits before sampling RawImage UVs."""
    meta = png.with_name(png.name + ".meta")
    if not meta.is_file() or meta.is_symlink():
        return src, Image.Resampling.BILINEAR
    with meta.open("rb") as stream:
        text = stream.read(65536).decode("utf-8-sig", "replace").replace("\r", "")
    importer = text.partition("platformSettings:")[0]
    mode = (
        Image.Resampling.NEAREST
        if re.search(r"(?m)^ +filterMode: *0 *$", importer)
        else Image.Resampling.BILINEAR
    )
    settings = re.split(
        r"(?m)^ +-[ ]+serializedVersion:", text.partition("platformSettings:")[2]
    )
    default = next(
        (
            v
            for v in settings
            if re.search(r"(?m)^ +buildTarget: *DefaultTexturePlatform *$", v)
        ),
        importer,
    )
    match = re.search(r"(?m)^ +maxTextureSize: *(\d+) *$", default)
    if match and 0 < int(match[1]) < max(src.size):
        scale = int(match[1]) / max(src.size)
        dims = tuple(max(1, round(n * scale)) for n in src.size)
        if re.search(r"(?m)^ +alphaIsTransparency: *0 *$", importer):
            # Keep color in transparent texels when Unity disables color dilation.
            src = Image.merge(
                "RGBA", [c.resize(dims, Image.Resampling.BILINEAR) for c in src.split()]
            )
        else:
            src = src.resize(dims, Image.Resampling.BILINEAR)
    return src, mode


def texture(png, size, data, scale, warnings, path, pivot=None, reference_ppu=100):
    with Image.open(png) as original:
        if original.width * original.height > 32000000:
            raise ValueError("Texture exceeds pixel budget")
        src = original.convert("RGBA")
    mode = data.get("m_Type", 0)
    file_id = data.get("m_Sprite", {}).get("fileID", 0)
    region_border = None
    if mode in (1, 2) or file_id not in (0, 21300000):
        metadata = png.with_name(png.name + ".meta")
        meta = (
            metadata.read_text("utf-8-sig")
            if metadata.is_file() and not metadata.is_symlink()
            else ""
        )
        if file_id not in (0, 21300000) and "spriteSheet:" in meta:
            src, region_border = sprite_region(src, meta, file_id)
            if not src:
                warnings.append(path + ": unresolved sprite region")
                return Image.new("RGBA", size)
    if "m_Texture" in data:
        src, filter_mode = raw_import(src, png)
        uv = data["m_UVRect"]
        x, y, w, h = (uv[k] for k in ("x", "y", "width", "height"))
        if 0 <= x < x + w <= 1 and 0 <= y < y + h <= 1:
            return src.resize(
                size,
                resample=filter_mode,
                box=(
                    x * src.width,
                    (1 - y - h) * src.height,
                    (x + w) * src.width,
                    (1 - y) * src.height,
                ),
            )
        return sample_uv(src, size, uv)
    if mode in (1, 2):
        spec = re.search(r"spriteBorder: *\{([^}]+)", meta)
        if spec or region_border or mode == 2:
            border = region_border or (
                [float(n.split(":")[1]) for n in spec[1].split(",")]
                if spec
                else [0] * 4
            )
            ppu = re.search(r"spritePixelsToUnits: *([0-9.]+)", meta)
            factor = (
                scale
                * reference_ppu
                / (float(ppu[1]) if ppu else 100)
                / max(0.01, data.get("m_PixelsPerUnitMultiplier", 1))
            )
            if mode == 2 or any(border):
                return sliced(
                    src,
                    size,
                    border,
                    factor,
                    data.get("m_FillCenter", 1),
                    tiled=mode == 2,
                )
        else:
            warnings.append(path + ": missing slice metadata")
    if data.get("m_PreserveAspect"):
        ratio = min(size[0] / src.width, size[1] / src.height)
        dims = tuple(max(1, round(n * ratio)) for n in src.size)
        dest = Image.new("RGBA", size)
        pivot = pivot or dict(x=0.5, y=0.5)
        dest.paste(
            src.resize(dims),
            (
                round((size[0] - dims[0]) * pivot["x"]),
                round((size[1] - dims[1]) * (1 - pivot["y"])),
            ),
        )
        return dest
    return src.resize(size, Image.Resampling.BILINEAR)


def sprite_region(src, meta, file_id):
    import yaml

    importer = yaml.safe_load(meta)["TextureImporter"]
    sheet = importer["spriteSheet"]
    names = sheet.get("nameFileIdTable") or {}
    for item in importer.get("internalIDToNameTable") or []:
        names[item["second"]] = item["first"].get(213)
    for sprite in sheet.get("sprites") or []:
        if (sprite.get("internalID") or names.get(sprite["name"])) != file_id:
            continue
        rect = sprite["rect"]
        x, y, w, h = [round(rect[k]) for k in ("x", "y", "width", "height")]
        if min(x, y) < 0 or min(w, h) <= 0 or x + w > src.width or y + h > src.height:
            raise ValueError("Invalid sprite rectangle")
        return src.crop((x, src.height - y - h, x + w, src.height - y)), [
            sprite.get("border", {}).get(k, 0) for k in "xyzw"
        ]
    return None, None


def sample_uv(src, size, uv):
    import numpy as np

    x, y, w, h = (uv[k] for k in ("x", "y", "width", "height"))
    u = (((np.arange(size[0]) + 0.5) / size[0] * w + x) % 1 * src.width).astype(
        int
    ) % src.width
    v = (
        ((np.arange(size[1]) + 0.5) / size[1] * h + 1 - y - h) % 1 * src.height
    ).astype(int) % src.height
    return Image.fromarray(np.asarray(src)[v[:, None], u])


def fill_image(layer, data):
    from PIL import ImageDraw

    amount = max(0, min(1, data.get("m_FillAmount", 1)))
    if amount >= 1:
        return layer
    method = data.get("m_FillMethod", 0)
    origin = data.get("m_FillOrigin", 0)
    w, h = layer.size
    mask = Image.new("L", (w, h))
    if method < 2:
        extent = round((h if method else w) * amount)
        if method == 0:
            box = (w - extent, 0, w, h) if origin else (0, 0, extent, h)
        else:
            box = (0, 0, w, extent) if origin else (0, h - extent, w, h)
        mask.paste(255, box)
    elif amount > 0:
        # Unity sweeps in normalized quad coordinates.
        center = (
            [(0, 1), (0, 0), (1, 0), (1, 1)],
            [(0.5, 1), (0, 0.5), (0.5, 0), (1, 0.5)],
            [(0.5, 0.5)] * 4,
        )[method - 2][origin]
        arc = (90, 180, 360)[method - 2]
        start = (270, 180, 90)[method - 2] + 90 * origin
        if data.get("m_FillClockwise", 1):
            end = start + arc * amount
        else:
            end = start + arc
            start = end - arc * amount
        unit = Image.new("L", (1024, 1024))
        x, y = [round(v * 1024) for v in center]
        ImageDraw.Draw(unit).pieslice(
            (x - 2048, y - 2048, x + 2048, y + 2048), start, end, fill=255
        )
        mask = unit.resize((w, h), Image.Resampling.BILINEAR)
    from PIL import ImageChops

    layer.putalpha(ImageChops.multiply(layer.getchannel("A"), mask))
    return layer


def preferred_image(path, graphic, rect, element, group, reference_ppu):
    """A controlled zero-sized Image gets its preferred size from the sprite."""
    missing = [
        (i, field)
        for i, field in enumerate(("Width", "Height"))
        if group.get("m_ChildControl" + field, True)
        and rect["m_SizeDelta"]["xy"[i]] <= 0
        and element.get("m_Preferred" + field, -1) < 0
    ]
    if not path or not missing or graphic.get("m_Type", 0) not in (0, 3):
        return element
    meta = path.with_name(path.name + ".meta")
    text = (
        meta.read_text("utf-8-sig") if meta.is_file() and not meta.is_symlink() else ""
    )
    unit = re.search(r"spritePixelsToUnits: *([0-9.]+)", text)
    factor = reference_ppu / max(0.01, float(unit[1]) if unit else 100)
    with Image.open(path) as src:
        dims = src.size
        file_id = graphic.get("m_Sprite", {}).get("fileID", 0)
        if file_id not in (0, 21300000) and "spriteSheet:" in text:
            if src.width * src.height > 32000000:
                raise ValueError("Texture exceeds pixel budget")
            region, _ = sprite_region(src, text, file_id)
            if not region:
                return element
            dims = region.size
    return element | {"m_Preferred" + f: dims[i] * factor for i, f in missing}
