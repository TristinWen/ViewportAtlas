"""Texture sampling for simple sprites, 9-slice borders and RawImage."""

import math
import re
import struct

import yaml
from PIL import Image
from atlas_quality import warning


def cuts(length, a, b, scale):
    factor = min(scale, length / (a + b)) if a + b else scale
    start = round(a * factor)
    end = round(length - b * factor)
    return [0, start, max(start, end), length]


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


def decoder_support():
    """Available readers in this Pillow build, without probing project files."""
    from offline_assets import IMAGE_SUFFIXES

    Image.init()
    extensions = Image.registered_extensions()
    return {
        suffix: extensions.get(suffix) if extensions.get(suffix) in Image.OPEN else None
        for suffix in IMAGE_SUFFIXES
    }


def sampled_texture(
    index, png, size, data, scale, warnings, path, pivot, ppu, window=None
):
    """Cache pre-tint raster samples per request. Callers may mutate returned layers."""
    cost = (
        size[0] * size[1] * 4
        if not window
        else (window[2] - window[0]) * (window[3] - window[1]) * 4
    )
    packed = None
    source = png
    if "m_Sprite" in data and png.suffix.lower() == ".asset":
        from offline_assets import IMAGE_SUFFIXES

        try:
            file_id = data["m_Sprite"].get("fileID", 0)
            records = vars(index).setdefault("sprite_records", {})
            if (png, file_id) not in records:
                if len(records) >= 128:
                    records.clear()
                records[png, file_id] = serialized_sprite(png, file_id, index)
            packed = records[png, file_id]
            # Replay the underlying dependency even on a raster cache hit.
            if packed.get("atlasGuid"):
                index.get(packed["atlasGuid"])
            source = index.get(packed["guid"])
            if not source or source.suffix.lower() not in IMAGE_SUFFIXES:
                raise PackedSpriteError("missing external atlas texture")
        except (OSError, UnicodeError, yaml.YAMLError, PackedSpriteError) as error:
            reason = (
                str(error)
                if isinstance(error, PackedSpriteError)
                else "unreadable Sprite serialization"
            )
            index.texture_info[png] = {"unresolved": reason}
            warnings.append(
                warning(f"{path}: {reason}", "texture-unresolved", path, "Image")
            )
            return Image.new("RGBA", size)

    def render():
        info = {}
        try:
            image = texture(
                source,
                size,
                data,
                scale,
                warnings,
                path,
                pivot,
                ppu,
                index.platform,
                info,
                packed,
                window,
                getattr(index, "raw_cache", None),
                index.samples
                if window and index.samples.enabled and cost >= 1024**2
                else None,
            )
        except PackedSpriteError as error:
            info = {"unresolved": str(error)}
            warnings.append(
                warning(f"{path}: {error}", "texture-unresolved", path, "Image")
            )
            image = Image.new("RGBA", size)
        except (
            OSError,
            Image.DecompressionBombError,
            yaml.YAMLError,
            UnicodeError,
        ) as error:
            reason = (
                "unreadable metadata"
                if isinstance(error, (yaml.YAMLError, UnicodeError))
                else "unavailable decoder or damaged image"
            )
            try:
                with png.open("rb") as stream:
                    if stream.read(64).startswith(
                        b"version https://git-lfs.github.com/spec/v1"
                    ):
                        reason = "Git LFS pointer"
            except OSError:
                reason = "unavailable source"
            readers = decoder_support()
            if (
                source.suffix.lower() in readers
                and readers[source.suffix.lower()] is None
            ):
                reason = "decoder unavailable"
            warnings.append(
                warning(
                    f"{path}: {source.suffix.lower()} texture ({reason})",
                    "texture-unresolved",
                    path,
                    "Image",
                )
            )
            info = {
                "unresolved": reason,
                "missingDecoders": [
                    suffix for suffix, name in readers.items() if not name
                ],
            }
            image = Image.new("RGBA", size)
        index.texture_info[png] = info
        return image

    key = (
        png,
        index.platform,
        window,
        data.get("m_UseSpriteMesh", 0),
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
    sample = index.samples.get(key)
    if sample is not None:
        image, info = sample
        index.texture_info[png] = info.copy()
        return image.copy()
    count = len(warnings)
    image = render()
    if (
        len(warnings) == count
        and index.samples.enabled
        and not (window and cost >= 1024**2 and "wrap" in index.texture_info[png])
        and cost <= index.samples.budget // 2
    ):
        index.samples.put(key, (image.copy(), index.texture_info[png].copy()), cost)
    return image


def raw_import(src, png, platform="DefaultTexturePlatform", info=None, sheet_size=None):
    """Honor a platform override only when it is explicitly enabled."""
    info = {} if info is None else info
    info.update(
        sourceSize=src.size,
        importedSize=src.size,
        requestedPlatform=platform,
        platform="DefaultTexturePlatform",
    )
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

    def wrap(key):
        value = re.search(r"(?m)^ +" + key + r": *([0-3]) *$", importer)
        return int(value[1]) if value else None

    common = wrap("wrapMode")
    u, v = wrap("wrapU"), wrap("wrapV")
    if u is not None or v is not None or common is not None:
        info["wrap"] = (
            common or 0 if u is None else u,
            common or 0 if v is None else v,
        )
    info["filter"] = "point" if mode == Image.Resampling.NEAREST else "bilinear"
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
    fallback = default
    for entry in settings:
        if re.search(
            r"(?m)^ +buildTarget: *" + re.escape(platform) + r" *$", entry
        ) and re.search(r"(?m)^ +overridden: *1 *$", entry):
            default = entry
            info["platform"] = platform
            break

    def property_value(name, base):
        if name not in text:
            return base
        for block in (default, fallback, importer):
            match = re.search(r"(?m)^ +" + name + r": *(-?\d+) *$", block)
            if match:
                return int(match[1])
        return base

    limit = property_value("maxTextureSize", 0)
    compression = property_value("textureCompression", 0)
    texture_format = property_value("textureFormat", -1)
    if compression or texture_format not in (-1, 1, 3, 4, 5, 14):
        info["compression"] = "uncompressed approximation"
        info["compressionSettings"] = dict(
            format=texture_format,
            mode=compression,
            quality=property_value("compressionQuality", 50),
            crunch=bool(property_value("crunchedCompression", 0)),
        )
    full = sheet_size or src.size
    dims = full
    if "nPOTScale:" in importer and property_value("textureType", 0) != 8:
        npot = property_value("nPOTScale", 0)
        if npot in (1, 2, 3):

            def power(n):
                lower = 1 << (n.bit_length() - 1)
                return (
                    lower
                    if lower == n or npot == 3 or (npot == 1 and n * 2 < lower * 3)
                    else lower * 2
                )

            dims = tuple(power(n) for n in full)
            info["npotScale"] = npot
    if limit > 0:
        info["maxTextureSize"] = limit
        if limit < max(dims):
            dims = tuple(max(1, round(n * limit / max(dims))) for n in dims)
    if dims != full:
        info["importedSheetSize"] = dims
        dims = tuple(max(1, round(src.size[i] * dims[i] / full[i])) for i in range(2))
        if dims[0] * dims[1] > 32_000_000:
            raise ValueError("Scaled texture exceeds pixel budget")
        if re.search(r"(?m)^ +alphaIsTransparency: *0 *$", importer):
            # Keep color in transparent texels when Unity disables color dilation.
            src = Image.merge(
                "RGBA", [c.resize(dims, Image.Resampling.BILINEAR) for c in src.split()]
            )
        else:
            src = src.resize(dims, Image.Resampling.BILINEAR)
    info["importedSize"] = src.size
    return src, mode


def read_sprite_meta(png):
    meta = png.with_name(png.name + ".meta")
    if meta.is_file() and not meta.is_symlink() and meta.stat().st_size <= 8_000_000:
        return meta.read_text("utf-8-sig")
    return ""


def is_region(text, file_id):
    return file_id not in (0, 21300000) or (
        file_id == 21300000 and bool(re.search(r"(?m)^ +spriteMode: *2\s*$", text))
    )


def raw_uv(src, size, data, info, filter_mode, window, cache=None, identity=None):
    uv = data["m_UVRect"]
    x, y, w, h = (uv[k] for k in ("x", "y", "width", "height"))
    if "wrap" not in info and 0 <= x < x + w <= 1 and 0 <= y < y + h <= 1:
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
    wrap = info.get("wrap", (0, 0))
    if (
        cache is not None
        and window
        and "wrap" in info
        and src.width * src.height <= 1024 * 1024
    ):
        return tiled_window(src, size, uv, wrap, filter_mode, window, cache, identity)
    return sample_uv(src, size, uv, wrap, filter_mode, window)


def tiled_window(src, size, uv, wrap, mode, window, cache, identity):
    """A moving crop reuses the same texel centers across screen sizes."""
    step = 384
    l, t, r, b = window
    out = Image.new("RGBA", (r - l, b - t))
    base = (
        "uv-tile",
        identity,
        size,
        tuple(uv[k] for k in ("x", "y", "width", "height")),
        tuple(wrap),
        mode,
    )
    for y in range(t // step * step, b, step):
        for x in range(l // step * step, r, step):
            key = (base, x, y)
            tile = cache.get(key)
            if tile is None:
                bounds = (x, y, min(x + step, size[0]), min(y + step, size[1]))
                tile = sample_uv(src, size, uv, wrap, mode, bounds)
                cache.put(key, tile, tile.width * tile.height * 4)
            out.paste(tile, (x - l, y - t))
    return out


def texture(
    png,
    size,
    data,
    scale,
    warnings,
    path,
    pivot=None,
    reference_ppu=100,
    platform="DefaultTexturePlatform",
    info=None,
    packed=None,
    window=None,
    raw_cache=None,
    tile_cache=None,
):
    info = {} if info is None else info
    reuse = (
        raw_cache is not None
        and "m_Texture" in data
        and "m_Sprite" not in data
        and not packed
        and not data.get("m_Type")
    )
    if reuse:
        cached = raw_cache.get((png, platform))
        if cached is not None:
            pixels, filter_mode, metadata = cached
            info.update(metadata)
            return raw_uv(
                pixels,
                size,
                data,
                info,
                filter_mode,
                window,
                tile_cache,
                (png, platform),
            )
    warning_count = len(warnings)
    with Image.open(png) as original:
        if original.width * original.height > 32000000:
            raise ValueError("Texture exceeds pixel budget")
        info["decoder"] = original.format
        if original.format == "PSD":
            info["decodeMode"] = "merged composite"
        elif getattr(original, "is_animated", False):
            info["decodeMode"] = "first frame"
            warnings.append(
                warning(
                    path + ": animated texture sampled at frame zero",
                    "approximation",
                    path,
                    "Image",
                )
            )
        src = original.convert("RGBA")
    info.update(sourceSize=src.size, importedSize=src.size)
    original_size = src.size
    mode = data.get("m_Type", 0)
    file_id = data.get("m_Sprite", {}).get("fileID", 0)
    region_border = None
    mesh = data.get("m_UseSpriteMesh") and not mode and "m_Texture" not in data
    if packed:
        src = unpack_sprite(src, packed, info)
        region_border = packed["border"]
        meta = ""
    elif mesh or mode in (1, 2) or file_id:
        meta = read_sprite_meta(png)
        if is_region(meta, file_id) and "spriteSheet:" not in meta:
            warnings.append(
                warning(
                    path
                    + f": no sprite sheet metadata for fileID={file_id}; using full texture",
                    "texture-unresolved",
                    path,
                    "Image",
                )
            )
        if is_region(meta, file_id) and "spriteSheet:" in meta:
            src, region_border = sprite_region(src, meta, file_id, info)
            if not src:
                info["unresolved"] = "sprite region not found"
                warnings.append(
                    warning(
                        path
                        + f": unresolved sprite region fileID={file_id}, candidates={info.get('spriteCandidates', [])}",
                        "texture-unresolved",
                        path,
                        "Image",
                    )
                )
                return Image.new("RGBA", size)
    sprite = info.pop("_sprite", None)
    triangles = None
    if mesh:
        if sprite is None and "spriteSheet:" in meta and not is_region(meta, file_id):
            sprite = sprite_importer(meta).get("spriteSheet")
        triangles = triangle_geometry(sprite, src.size)
        if triangles:
            info["geometry"] = "sprite triangles"
            info["triangleCount"] = len(triangles)
        elif isinstance(sprite, dict) and mesh_clip(src, sprite.get("outline") or []):
            info["geometry"] = "sprite outline"
        else:
            warnings.append(
                warning(
                    path + ": sprite mesh unavailable, rectangular approximation",
                    "approximation",
                    path,
                    "Image",
                )
            )
            info["geometry"] = "rectangle approximation"
    if "m_Texture" in data:
        src, filter_mode = raw_import(src, png, platform, info)
        if reuse and len(warnings) == warning_count:
            raw_cache.put(
                (png, platform),
                (src, filter_mode, info.copy()),
                src.width * src.height * 4,
            )
        return raw_uv(
            src,
            size,
            data,
            info,
            filter_mode,
            window,
            tile_cache if reuse and len(warnings) == warning_count else None,
            (png, platform),
        )
    # Sprite rectangles reference the unscaled source. Apply the texture
    # limit after selecting the region and maintain logical border widths.
    before = src.size
    src, filter_mode = raw_import(src, png, platform, info, original_size)
    if original_size != before:
        info["sheetSize"] = original_size
    reduction = src.width / before[0]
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
                / (
                    packed["ppu"]
                    if packed
                    else max(0.01, float(ppu[1]))
                    if ppu
                    else 100
                )
                / max(0.01, data.get("m_PixelsPerUnitMultiplier", 1))
            )
            if mode == 2 or any(border):
                return sliced(
                    src,
                    size,
                    [n * reduction for n in border],
                    factor / reduction,
                    data.get("m_FillCenter", 1),
                    tiled=mode == 2,
                )
        else:
            warnings.append(
                warning(
                    path + ": missing slice metadata",
                    "texture-unresolved",
                    path,
                    "Image",
                )
            )
    if data.get("m_PreserveAspect"):
        ratio = min(size[0] / src.width, size[1] / src.height)
        dims = tuple(max(1, round(n * ratio)) for n in src.size)
        dest = Image.new("RGBA", size)
        pivot = pivot or dict(x=0.5, y=0.5)
        dest.paste(
            clip_triangles(src.resize(dims), triangles),
            (
                round((size[0] - dims[0]) * pivot["x"]),
                round((size[1] - dims[1]) * (1 - pivot["y"])),
            ),
        )
        return dest
    return clip_triangles(src.resize(size, filter_mode), triangles)


class PackedSpriteError(ValueError):
    pass


def atlas_record(index, link, key):
    from offline_assets import HEADER, LOADER

    atlas = index.get(link["guid"]) if index else None
    if not key or not atlas or atlas.suffix.lower() not in (".asset", ".spriteatlas"):
        raise PackedSpriteError("missing SpriteAtlas render data")
    if atlas.stat().st_size > 8_000_000:
        raise PackedSpriteError("SpriteAtlas exceeds metadata budget")
    parts = HEADER.split(atlas.read_text("utf-8-sig"))
    for i in range(1, len(parts), 3):
        if parts[i] != str(link["fileID"]):
            continue
        doc = yaml.load(parts[i + 2], Loader=LOADER).get("SpriteAtlas", {})
        matches = [
            pair["second"]
            for pair in doc.get("m_RenderDataMap", [])
            if pair.get("first") == key
        ]
        if len(matches) == 1:
            return matches[0]
    raise PackedSpriteError("absent or ambiguous SpriteAtlas render key")


def packed_geometry(sprite, dims, ppu):
    """Recover legacy positions or a single interleaved float32 position stream."""
    rd = sprite.get("m_RD") or {}
    pivot = sprite.get("m_Pivot") or {"x": 0.5, "y": 0.5}
    points = rd.get("vertices")
    indices = rd.get("indices")
    if not points and rd.get("m_VertexData"):
        data = rd["m_VertexData"]
        channels = data.get("m_Channels")
        count = data.get("m_VertexCount", 0)
        if not channels or not 3 <= count <= 65536:
            return None
        position = channels[0]
        if (
            position.get("stream", 0) != 0
            or position.get("format", 0) != 0
            or position.get("dimension", 0) not in (2, 3, 4)
        ):
            return None
        widths = (4, 2, 1, 1, 2, 2, 1, 1, 2, 2, 4, 4)
        stride = max(
            c["offset"] + widths[c["format"]] * c["dimension"]
            for c in channels
            if c.get("stream", 0) == 0 and c.get("dimension")
        )
        offset = position["offset"]
        buffer = bytes.fromhex(data["_typelessdata"])
        if not 0 <= offset <= stride - 8 or not count * stride <= len(buffer):
            return None
        points = [
            dict(x=x, y=y)
            for x, y in (
                struct.unpack_from("<ff", buffer, n * stride + offset)
                for n in range(count)
            )
        ]
        indices = rd.get("m_IndexBuffer")
        sub = rd.get("m_SubMeshes") or []
        if len(sub) > 1 or any(
            s.get(k, 0) for s in sub for k in ("firstByte", "baseVertex", "topology")
        ):
            return None
        if sub and isinstance(indices, str):
            indices = indices[: 4 * sub[0]["indexCount"]]
    if not points or len(points) > 65536 or not indices:
        return None
    coords = [v.get("pos", v) for v in points]
    vertices = [
        {axis: coord[axis] * ppu + dims[i] * pivot[axis] for i, axis in enumerate("xy")}
        for coord in coords
    ]
    return {"vertices": vertices, "indices": indices}


def serialized_sprite(asset, file_id, index=None):
    """A text-serialized Sprite may explicitly reference its external atlas.

    A TextureImporter source sheet is already upright. Never infer packing
    by looking at its dimensions or the settings of an unrelated SpriteAtlas.
    """
    from offline_assets import HEADER, LOADER

    if asset.stat().st_size > 8_000_000:
        raise PackedSpriteError("serialized Sprite exceeds metadata budget")
    parts = HEADER.split(asset.read_text("utf-8-sig"))
    text = next(
        (parts[i + 2] for i in range(1, len(parts), 3) if parts[i] == str(file_id)),
        None,
    )
    if not text or not text.lstrip().startswith("Sprite:"):
        raise PackedSpriteError("no serialized Sprite for the requested fileID")
    try:
        text = re.sub(
            r"(?m)^( +(?:_typelessdata|indices|m_IndexBuffer): *)([0-9a-fA-F]+) *\r?$",
            r"\1'\2'",
            text,
        )
        sprite = yaml.load(text, Loader=LOADER)["Sprite"]
        link = sprite.get("m_SpriteAtlas") or {}
        rd = (
            atlas_record(index, link, sprite.get("m_RenderDataKey"))
            if link.get("guid")
            else sprite["m_RD"]
        )
        guid = rd.get("texture", {}).get("guid")
        if not isinstance(guid, str) or not re.fullmatch("[0-9a-fA-F]{32}", guid):
            raise PackedSpriteError("embedded or indirect atlas texture unavailable")
        if rd.get("alphaTexture", {}).get("fileID"):
            raise PackedSpriteError("split alpha atlas unavailable")
        if rd.get("downscaleMultiplier", 1) != 1:
            raise PackedSpriteError("scaled atlas mapping unavailable")
        flags = int(rd.get("settingsRaw", 0))
        rotation = (flags >> 2) & 15 if flags & 1 else 0
        if rotation not in (0, 1, 2, 3, 4):
            raise PackedSpriteError("unsupported atlas packing rotation")
        tight = bool(flags & 1 and not flags & 2)
        dims = tuple(round(sprite["m_Rect"][k]) for k in ("width", "height"))
        ppu = float(sprite.get("m_PixelsToUnits", 100))
        if (
            min(dims) < 1
            or dims[0] * dims[1] > 32_000_000
            or not math.isfinite(ppu)
            or ppu <= 0
        ):
            raise PackedSpriteError("invalid original sprite dimensions")
        region = tuple(
            round(rd["textureRect"][k]) for k in ("x", "y", "width", "height")
        )
        offset = tuple(
            round(rd.get("textureRectOffset", {}).get(k, 0)) for k in ("x", "y")
        )
        border = [float(sprite.get("m_Border", {}).get(k, 0)) for k in "xyzw"]
        if any(not math.isfinite(n) or n < 0 for n in border):
            raise PackedSpriteError("invalid sprite border")
        try:
            geometry = packed_geometry(sprite, dims, ppu)
        except (
            TypeError,
            IndexError,
            KeyError,
            ValueError,
            AttributeError,
            OverflowError,
            struct.error,
        ):
            geometry = None
        if tight and not triangle_geometry(geometry, dims):
            raise PackedSpriteError("tight packed atlas requires its original mesh")
        return {
            "atlasGuid": link.get("guid"),
            "mesh": geometry,
            "tight": tight,
            "guid": guid.lower(),
            "dims": dims,
            "rotation": rotation,
            "region": region,
            "offset": offset,
            "border": border,
            "ppu": ppu,
        }
    except PackedSpriteError:
        raise
    except (
        TypeError,
        AttributeError,
        KeyError,
        OverflowError,
        ValueError,
        RecursionError,
    ) as error:
        raise PackedSpriteError("invalid packed Sprite metadata") from error


def unpack_sprite(atlas, packed, info):
    x, y, w, h = packed["region"]
    if min(x, y) < 0 or min(w, h) < 1 or x + w > atlas.width or y + h > atlas.height:
        raise PackedSpriteError("packed sprite outside atlas")
    image = atlas.crop((x, atlas.height - y - h, x + w, atlas.height - y))
    undo = (
        None,
        Image.Transpose.FLIP_LEFT_RIGHT,
        Image.Transpose.FLIP_TOP_BOTTOM,
        Image.Transpose.ROTATE_180,
        Image.Transpose.ROTATE_90,
    )[packed["rotation"]]
    if undo is not None:
        image = image.transpose(undo)
    width, height = packed["dims"]
    left, bottom = packed["offset"]
    if (
        min(left, bottom) < 0
        or left + image.width > width
        or bottom + image.height > height
    ):
        raise PackedSpriteError("packed sprite trim exceeds original dimensions")
    if image.size != (width, height):
        original = Image.new("RGBA", (width, height))
        original.paste(image, (left, height - bottom - image.height))
        image = original
    if packed.get("tight"):
        clip_triangles(image, triangle_geometry(packed["mesh"], image.size))
        info["packingMode"] = "tight"
    info["_sprite"] = packed.get("mesh")
    info.update(
        spriteRect=[x, y, w, h],
        packingRotation=packed["rotation"],
        trimOffset=[left, bottom],
        inkBounds=image.getbbox(),
    )
    return image


def sprite_importer(meta):
    # Digit-only index buffers must not be coerced to integers by YAML.
    if "indices:" in meta:
        meta = re.sub(r"(?m)^( +indices: *)([0-9a-fA-F]{12,}) *\r?$", r"\1'\2'", meta)
    return yaml.safe_load(meta)["TextureImporter"]


def sprite_region(src, meta, file_id, info=None):
    info = {} if info is None else info
    importer = sprite_importer(meta)
    sheet = importer.get("spriteSheet") or {}
    names = sheet.get("nameFileIdTable") or {}
    for item in importer.get("internalIDToNameTable") or []:
        names[item["second"]] = item["first"].get(213, item["first"].get("213"))
    for sprite in sheet.get("sprites") or []:
        if (sprite.get("internalID") or names.get(sprite["name"])) != file_id:
            continue
        info["sprite"] = str(sprite.get("name", ""))[:96]
        info["_sprite"] = sprite
        rect = sprite["rect"]
        x, y, w, h = [round(rect[k]) for k in ("x", "y", "width", "height")]
        if min(x, y) < 0 or min(w, h) <= 0 or x + w > src.width or y + h > src.height:
            raise ValueError("Invalid sprite rectangle")
        region = src.crop((x, src.height - y - h, x + w, src.height - y))
        info["spriteRect"] = [x, y, w, h]
        info["inkBounds"] = region.getbbox()
        return region, [sprite.get("border", {}).get(k, 0) for k in "xyzw"]
    info["spriteCandidates"] = [
        str(x.get("name", ""))[:96] for x in (sheet.get("sprites") or [])[:5]
    ]
    return None, None


def triangle_geometry(sprite, size):
    """Validate Unity importer geometry in sprite-local pixel coordinates."""
    if not isinstance(sprite, dict):
        return None
    vertices = sprite.get("vertices")
    indices = sprite.get("indices")
    if not isinstance(vertices, list) or not 3 <= len(vertices) <= 65536:
        return None
    if isinstance(indices, str) and 12 <= len(indices) <= 393216:
        try:
            raw = bytes.fromhex(indices)
        except ValueError:
            return None
        # TextureImporter stores int32 indices. Sprite render data also
        # occurs with 16-bit indices. Reject ambiguous or malformed buffers.
        if len(raw) % 12 == 0:
            indices = [n for (n,) in struct.iter_unpack("<I", raw)]
        # Two 16-bit triangles have the same byte count as one 32-bit
        # triangle. A nonzero high word cannot index this vertex table.
        if len(raw) % 6 == 0 and (
            isinstance(indices, str) or any(n > 65535 for n in indices)
        ):
            indices = [n for (n,) in struct.iter_unpack("<H", raw)]
    if (
        not isinstance(indices, list)
        or not 3 <= len(indices) <= 98304
        or len(indices) % 3
    ):
        return None
    if any(type(i) is not int or not 0 <= i < len(vertices) for i in indices):
        return None
    try:
        points = [
            (float(v["x"]) / size[0], 1 - float(v["y"]) / size[1]) for v in vertices
        ]
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    if any(
        not math.isfinite(n) or not -0.001 <= n <= 1.001 for xy in points for n in xy
    ):
        return None
    result = []
    for i in range(0, len(indices), 3):
        a, b, c = (points[n] for n in indices[i : i + 3])
        if abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) > 1e-12:
            result.append((a, b, c))
    return result or None


def clip_triangles(image, triangles):
    """Rasterize at output size so enlarging a small sprite keeps a sharp edge."""
    if not triangles:
        return image
    from PIL import ImageChops, ImageDraw

    mask = Image.new("L", image.size)
    draw = ImageDraw.Draw(mask)
    for triangle in triangles:
        draw.polygon(
            [(x * image.width - 0.5, y * image.height - 0.5) for x, y in triangle],
            fill=255,
        )
    image.putalpha(ImageChops.multiply(image.getchannel("A"), mask))
    return image


def mesh_clip(image, outline):
    """Unity sprite importer outlines are centered and y-up."""
    from PIL import ImageChops, ImageDraw

    mask = Image.new("L", image.size)
    draw = ImageDraw.Draw(mask)
    found = False
    for polygon in outline:
        if not isinstance(polygon, list) or not 3 <= len(polygon) <= 65536:
            continue
        try:
            vertices = [
                (image.width / 2 + float(v["x"]), image.height / 2 - float(v["y"]))
                for v in polygon
            ]
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if any(not math.isfinite(n) or abs(n) > 1e7 for pt in vertices for n in pt):
            continue
        draw.polygon(vertices, fill=255)
        found = True
    if found:
        image.putalpha(ImageChops.multiply(image.getchannel("A"), mask))
    return found


def sample_uv(src, size, uv, wrap=(0, 0), mode=Image.Resampling.NEAREST, window=None):
    """Address each tap independently across repeat, clamp and mirror seams."""
    import numpy as np

    x, y, w, h = (uv[k] for k in ("x", "y", "width", "height"))
    if not np.isfinite([x, y, w, h]).all() or max(abs(n) for n in (x, y, w, h)) > 1e8:
        raise ValueError("Invalid texture coordinates")
    if (x, y, w, h) == (0, 0, 1, 1) and size == src.size:
        return src.crop(window) if window else src.copy()

    def address(i, n, policy):
        if policy == 1:
            return np.clip(i, 0, n - 1)
        if policy == 2:
            pos = i % (2 * n)
            return np.minimum(pos, 2 * n - 1 - pos)
        if policy == 3:
            return np.clip(np.where(i < 0, -i - 1, i), 0, n - 1)
        return i % n

    u = ((np.arange(size[0]) + 0.5) / size[0] * w + x) * src.width
    v = ((np.arange(size[1]) + 0.5) / size[1] * h + 1 - y - h) * src.height
    if window:
        l, t, r, b = window
        u, v = u[l:r], v[t:b]
        size = len(u), len(v)
    pixels = np.asarray(src)
    if mode == Image.Resampling.NEAREST:
        a = address(np.floor(u).astype(np.int64), src.width, wrap[0])
        b = address(np.floor(v).astype(np.int64), src.height, wrap[1])
        return Image.fromarray(pixels[b[:, None], a])

    def taps(coords, n, policy):
        coords = coords - 0.5
        lower = np.floor(coords).astype(np.int64)
        return (
            address(lower, n, policy),
            address(lower + 1, n, policy),
            (coords - lower).astype(np.float32),
        )

    a, b, wx = taps(u, src.width, wrap[0])
    c, d, wy = taps(v, src.height, wrap[1])
    stride = max(1, 131072 // size[0])
    out = np.empty((size[1], size[0], *pixels.shape[2:]), dtype=np.uint8)
    if pixels.ndim == 3:
        wx = wx[:, None]
        wy = wy[:, None]
    for start in range(0, size[1], stride):
        part = slice(start, start + stride)
        # Upscaled or repeating textures share most horizontal tap pairs.
        # Interpolate a row once within a bounded tile, without changing
        # coordinate precision, sampling at seams, or rounding to 8 bits early.
        indexes = np.concatenate((c[part], d[part]))
        unique, inverse = np.unique(indexes, return_inverse=True)
        row = unique[:, None]
        merged = pixels[row, a] * (1 - wx) + pixels[row, b] * wx
        split = len(indexes) // 2
        top = merged[inverse[:split]]
        lower = merged[inverse[split:]]
        frac = wy[part, None]
        out[part] = np.clip(top * (1 - frac) + lower * frac + 0.5, 0, 255).astype(
            np.uint8
        )
    return Image.fromarray(out)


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
    if path.suffix.lower() == ".asset":
        try:
            record = serialized_sprite(
                path, graphic.get("m_Sprite", {}).get("fileID", 0)
            )
        except (OSError, UnicodeError, yaml.YAMLError, PackedSpriteError):
            return element
        return element | {
            "m_Preferred" + f: record["dims"][i] * reference_ppu / record["ppu"]
            for i, f in missing
        }
    try:
        text = read_sprite_meta(path)
        opened = Image.open(path)
    except (OSError, Image.DecompressionBombError, UnicodeError):
        return element
    unit = re.search(r"spritePixelsToUnits: *([0-9.]+)", text)
    factor = reference_ppu / max(0.01, float(unit[1]) if unit else 100)
    with opened as src:
        dims = src.size
        file_id = graphic.get("m_Sprite", {}).get("fileID", 0)
        if is_region(text, file_id) and "spriteSheet:" in text:
            if src.width * src.height > 32000000:
                raise ValueError("Texture exceeds pixel budget")
            region, _ = sprite_region(src, text, file_id)
            if not region:
                return element
            dims = region.size
    return element | {"m_Preferred" + f: dims[i] * factor for i, f in missing}
