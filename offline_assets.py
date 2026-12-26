"""Read-only, request-scoped Unity asset lookup and prefab expansion."""

import re
from collections import OrderedDict
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path

import yaml

from offline_sources import SourcePolicy

IMAGE_SUFFIXES = (
    ".png",
    ".jpeg",
    ".jpg",
    ".bmp",
    ".psd",
    ".tga",
    ".webp",
    ".tif",
    ".tiff",
    ".dds",
    ".jpe",
    ".jfif",
    ".gif",
)
FONT_SUFFIXES = (".ttf", ".otf", ".ttc")
META_SUFFIXES = tuple(
    f"{s}.meta"
    for s in (
        *IMAGE_SUFFIXES,
        *FONT_SUFFIXES,
        ".mat",
        ".prefab",
        ".asset",
        ".txt",
        ".spriteatlas",
    )
)

HEADER = re.compile(r"^--- !u!\d+ &(-?\d+)( stripped)?[ \t\r]*$", re.MULTILINE)
LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


class ElementCache:
    """Bounded, request-scoped LRU. Store each sample with its own metadata."""

    def __init__(self, enabled, unit, budget, max_entries=512):
        self.enabled = enabled
        self.unit = unit
        self.max_entries = max_entries
        self.budget = budget
        self.entries = OrderedDict()
        self.used = self.hits = self.misses = self.evictions = 0

    def get(self, key):
        if self.enabled and key in self.entries:
            self.hits += 1
            self.entries.move_to_end(key)
            return self.entries[key][0]
        self.misses += 1
        return None

    def put(self, key, result, cost):
        if not self.enabled or cost > self.budget // 2 or key in self.entries:
            return
        while self.entries and (
            self.used + cost > self.budget or len(self.entries) >= self.max_entries
        ):
            _, (_, old) = self.entries.popitem(last=False)
            self.used -= old
            self.evictions += 1
        self.entries[key] = (result, cost)
        self.used += cost

    def stats(self):
        return {
            "hits": self.hits,
            "misses": self.misses,
            "evictions": self.evictions,
            "hitRate": round(self.hits / max(1, self.hits + self.misses), 4),
            "entries": len(self.entries),
            "maxEntries": self.max_entries,
            self.unit: self.used,
            "max" + self.unit.title(): self.budget,
        }

    def __deepcopy__(self, memo):
        return self


class AssetIndex:
    def __init__(self, root):
        self.root = Path(root).resolve()
        from project_rules import ProjectRules

        self.rules = ProjectRules(self.root)
        if (self.root / "ProjectSettings/ProjectVersion.txt").is_file() and not (
            self.rules.home / "candidates.json"
        ).exists():
            self.rules.scan()
        self.paths = {}
        self.warnings = []
        self.policy = SourcePolicy(self.root, self.rules.home, self.warnings)
        self.platform = self.policy.platform
        self.texture_info = {}
        self.inputs = {}
        self.blocks = OrderedDict()
        self.texture_sizes = {}
        self.samples = ElementCache(self.policy.render_cache, "bytes", 48 * 1024 * 1024)
        self.raw_cache = ElementCache(
            self.policy.render_cache, "bytes", 12 * 1024 * 1024, 64
        )
        self.branches = ElementCache(
            self.policy.render_cache, "bytes", 4 * 1024 * 1024, 64
        )
        self.measures = ElementCache(self.policy.render_cache, "clusters", 16384)
        self.ledger = None
        self.dependencies = set()
        self.styles = {}
        self.atlases = {}
        self.materials = {}
        self.remaining = self._scan()

    @property
    def sample_bytes(self):
        return self.samples.used

    def render_cache_stats(self):
        stats = {"texture": self.samples.stats(), "text": self.measures.stats()}
        if self.raw_cache.hits or self.raw_cache.misses:
            stats["rawImport"] = self.raw_cache.stats()
        if self.branches.hits or self.branches.misses:
            stats["branch"] = self.branches.stats()
        return stats

    def parse_block(self, block):
        if len(block) > 16384:
            return yaml.load(block, Loader=LOADER)
        if block not in self.blocks:
            if len(self.blocks) >= 512:
                self.blocks.popitem(last=False)
            self.blocks[block] = yaml.load(block, Loader=LOADER)
        self.blocks.move_to_end(block)
        return deepcopy(self.blocks[block])

    def _scan(self):
        for base in self.policy.roots:
            if base.is_symlink() or not base.resolve().is_relative_to(base):
                continue
            for meta in base.rglob("*.meta"):
                if not meta.name.lower().endswith(META_SUFFIXES):
                    continue
                if not meta.resolve().is_relative_to(base):
                    continue
                asset = meta.with_suffix("").resolve()
                if (
                    not asset.is_relative_to(base)
                    or not asset.is_file()
                    or not (asset.name.lower() + ".meta").endswith(META_SUFFIXES)
                ):
                    continue
                with meta.open("rb") as stream:
                    match = re.search(rb"(?m)^guid: ([a-f0-9]{32})", stream.read(512))
                if match:
                    guid = match[1].decode()
                    if guid in self.paths and self.paths[guid] != asset:
                        self.warnings.append(
                            f"Duplicate GUID {guid}, retaining {self.paths[guid].name} before {asset.name}"
                        )
                        continue
                    self.paths[guid] = asset
                    yield guid

    @contextmanager
    def capture(self, key):
        # The suite replaces dependencies for every case. Replay the complete
        # input set even when a parsed style or material is reused.
        outer, self.dependencies = self.dependencies, set()
        try:
            yield
            self.inputs[key] = self.dependencies
        finally:
            outer.update(self.dependencies)
            self.dependencies = outer

    def material(self, ref):
        key = ref.get("guid"), ref["fileID"]
        if key not in self.materials:
            from offline_material import read_material

            with self.capture(("mat", key)):
                self.materials[key] = read_material(self, ref)
        self.dependencies.update(self.inputs["mat", key])
        return self.materials[key]

    def project_tmp(self):
        """Read TMP Resources settings once, including indirect text tables."""
        if hasattr(self, "_tmp_settings"):
            self.dependencies.update(self.inputs["tmp"])
            return self._tmp_settings
        with self.capture("tmp"):
            settings = {}
            names = (
                [self.policy.tmp_settings]
                if self.policy.tmp_settings
                else [
                    "TextMesh Pro/Resources/TMP Settings.asset",
                    "Resources/TMP Settings.asset",
                ]
            )
            for name in names:
                asset = self.policy.resolve(name, (".asset",))
                if not asset:
                    if self.policy.tmp_settings:
                        self.track(None, name)
                        self.warnings.append("Configured TMP settings unavailable")
                    else:
                        self.dependencies.add(self.root / "Assets" / name)
                    continue
                self.track(asset, name)
                try:
                    if asset.stat().st_size > 1_000_000:
                        raise ValueError
                    parts = HEADER.split(asset.read_text("utf-8-sig"))
                    settings = yaml.load(
                        parts[3] if len(parts) > 3 else parts[0], Loader=LOADER
                    )["MonoBehaviour"]
                    if not isinstance(settings, dict):
                        raise ValueError
                    for key in (
                        "m_defaultFontAsset",
                        "m_defaultSpriteAsset",
                        "m_leadingCharacters",
                        "m_followingCharacters",
                    ):
                        if settings.get(key) and not isinstance(settings[key], dict):
                            raise ValueError
                    if settings.get("m_fallbackFontAssets") and not isinstance(
                        settings["m_fallbackFontAssets"], list
                    ):
                        raise ValueError
                except (
                    OSError,
                    KeyError,
                    ValueError,
                    TypeError,
                    yaml.YAMLError,
                    RecursionError,
                ):
                    self.warnings.append(
                        "Unreadable TMP settings; using local defaults"
                    )
                    settings = {}
                break
            tables = {}
            for field, key in (
                ("m_leadingCharacters", "noEnd"),
                ("m_followingCharacters", "noStart"),
            ):
                link = settings.get(field)
                override = self.policy.breaks.get(key + "File")
                if override:
                    text = self.track(
                        self.policy.resolve(override, (".txt",)), override
                    )
                elif isinstance(link, dict) and link.get("guid"):
                    text = self.get(link["guid"])
                else:
                    continue
                try:
                    if (
                        not text
                        or text.suffix.lower() != ".txt"
                        or text.stat().st_size > 65536
                    ):
                        raise ValueError
                    tables[key] = text.read_text("utf-8-sig").replace("\n", "")
                except (OSError, ValueError):
                    self.warnings.append(f"TMP line break table unavailable: {key}")
            tables.update(self.policy.breaks)
            self._tmp_settings = settings, tables
        return self._tmp_settings

    def inline_sprite(self, guid, name):
        # Bind lazily so authored plain text and overrides without <sprite>
        # need neither the serialized glyph table nor its texture.
        tables = vars(self).setdefault("_sprite_tables", {})
        key = ("inline", guid)
        if guid not in tables:
            with self.capture(key):
                if len(tables) >= 16:
                    tables.clear()
                tables[guid] = self.inline_sprites(guid)
        self.dependencies.update(self.inputs[key])
        return tables[guid].get(name)

    def inline_sprites(self, guid):
        source = self.get(guid)
        if (
            not source
            or source.suffix.lower() != ".asset"
            or source.stat().st_size > 8_000_000
        ):
            return {}
        try:
            parts = HEADER.split(source.read_text("utf-8-sig"))
            block = next(
                (
                    parts[i]
                    for i in range(3, len(parts), 3)
                    if "m_SpriteGlyphTable:" in parts[i]
                ),
                None,
            )
            if not block:
                return {}
            data = yaml.load(block, Loader=LOADER)["MonoBehaviour"]
            ref = data.get("spriteSheet") or data.get("m_SpriteSheet") or {}
            sheet = self.get(ref.get("guid"))
            if not sheet or sheet.suffix.lower() not in IMAGE_SUFFIXES:
                return {}
            glyphs = {g["m_Index"]: g for g in data["m_SpriteGlyphTable"][:4096]}
            records = {}
            for n, character in enumerate(data["m_SpriteCharacterTable"][:4096]):
                g = glyphs.get(character["m_GlyphIndex"])
                if not g or g.get("m_AtlasIndex", 0):
                    continue
                rect = g["m_GlyphRect"]
                bounds = tuple(
                    int(rect["m_" + k]) for k in ("X", "Y", "Width", "Height")
                )
                x, y, w, h = bounds
                if min(x, y) < 0 or min(w, h) < 1 or w * h > 4_000_000:
                    continue
                metrics = g.get("m_Metrics", {})
                height = max(1, metrics.get("m_Height", h))
                factor = (
                    min(4, max(0.01, g.get("m_Scale", 1) * character.get("m_Scale", 1)))
                    / height
                )
                spec = (
                    sheet,
                    bounds,
                    metrics.get("m_HorizontalAdvance", w) * factor,
                    metrics.get("m_Width", w) * factor,
                    height * factor,
                    metrics.get("m_HorizontalBearingX", 0) * factor,
                    metrics.get("m_HorizontalBearingY", height * 0.8) * factor,
                )
                records[str(n)] = spec
                if character.get("m_Name"):
                    records[str(character["m_Name"])] = spec
            return records
        except (
            yaml.YAMLError,
            OSError,
            TypeError,
            ValueError,
            KeyError,
            AttributeError,
            RecursionError,
        ):
            self.warnings.append("Unsupported TMP sprite asset")
            return {}

    def text_style(self, data):
        guid = data.get("m_fontAsset", {}).get("guid")
        legacy = data.get("m_FontData", {}).get("m_Font", {}).get("guid")
        settings, breaks = (
            self.project_tmp() if "m_FontData" not in data else ({}, self.policy.breaks)
        )
        default = settings.get("m_defaultFontAsset")
        if not guid and isinstance(default, dict):
            guid = default.get("guid")
        material = data.get("m_sharedMaterial", {}).get("guid", guid)
        sprite_guid = (data.get("m_spriteAsset") or {}).get("guid") or (
            settings.get("m_defaultSpriteAsset") or {}
        ).get("guid")
        key = guid or legacy, material, "m_FontData" in data, sprite_guid
        if key not in self.styles:
            with self.capture(("font", key)):
                fallbacks = []
                if guid:
                    style = self.single_style(guid, material)
                    seen = {guid}
                    pending = list(style.get("fallback_guids", ()))
                    while pending and len(seen) < 16:
                        child = pending.pop(0)
                        if child in seen:
                            continue
                        seen.add(child)
                        alt = self.single_style(child, child)
                        pending[:0] = alt.get("fallback_guids", ())
                        if alt.get("atlas") or alt.get("font"):
                            fallbacks.append(alt)
                    if pending:
                        self.warnings.append("TMP fallback chain hit 16-font limit")
                else:
                    font = self.get(legacy) if legacy else None
                    style = (
                        {"font": str(font)}
                        if font and font.suffix.lower() in FONT_SUFFIXES
                        else {}
                    )
                for link in (settings.get("m_fallbackFontAssets") or [])[:16]:
                    ref = link.get("guid") if isinstance(link, dict) else None
                    if ref and (not guid or ref not in seen):
                        alt = self.single_style(ref, ref)
                        if alt.get("atlas") or alt.get("font"):
                            fallbacks.append(alt)
                for spec in self.policy.fonts:
                    entry = spec if isinstance(spec, str) else spec["file"]
                    face = 0 if isinstance(spec, str) else spec.get("index", 0)
                    font = self.track(self.policy.resolve(entry, FONT_SUFFIXES), entry)
                    if font:
                        fallbacks.append(
                            {
                                "font": str(font),
                                "faceIndex": face,
                                "origin": "configured",
                            }
                        )
                    else:
                        self.warnings.append(
                            f"Unresolved fallback font: {Path(entry).name}"
                        )
                inline = {}
                if sprite_guid:
                    style["spriteLookup"] = lambda name: self.inline_sprite(
                        sprite_guid, name
                    )
                for key_name in self.policy.aliases:
                    if key_name.startswith("sprite:") and len(inline) < 8256:
                        texture = self.get(key_name)
                        if texture and texture.suffix.lower() in IMAGE_SUFFIXES:
                            inline[key_name[7:]] = texture
                style.update(
                    fallbacks=fallbacks,
                    breaks=breaks,
                    inline=inline,
                    shaping=self.policy.shaping,
                )
                style.update(
                    _measure_cache=self.measures,
                    _style_key=key,
                    effect_evidence=self.policy.effect_evidence,
                )
                self.styles[key] = style
        self.dependencies.update(self.inputs["font", key])
        return self.styles[key]

    def single_style(self, guid, material):
        from offline_atlas import load_atlas
        from offline_text import resolve_style

        style = resolve_style(self, guid, material)
        if guid not in self.atlases:
            path = self.get(guid)
            self.atlases[guid] = None
            if path and path.suffix.lower() == ".asset":
                try:
                    self.atlases[guid] = load_atlas(path, self.warnings)
                except (
                    KeyError,
                    ValueError,
                    TypeError,
                    ZeroDivisionError,
                    yaml.YAMLError,
                    AttributeError,
                    RecursionError,
                ):
                    self.warnings.append(
                        f"{path.name}: invalid TMP atlas, using font fallback"
                    )
        if self.atlases[guid]:
            style.update(atlas=self.atlases[guid], baseline=self.atlases[guid].baseline)
            style["atlas_path"] = str(self.get(guid))
        return style

    def start_index(self):
        """Read only validated positive mappings. Missing assets still use discovery."""
        from project_rules import load

        self.ledger = load(self.rules.home / "assets.json", {})
        if not isinstance(self.ledger, dict):
            self.ledger = {}

    def flush_index(self):
        from project_rules import save

        if self.ledger is not None:
            for guid, p in self.paths.items():
                if (
                    p is not None
                    and p.is_relative_to(self.root)
                    and guid not in self.policy.aliases
                ):
                    self.ledger[guid] = p.relative_to(self.root).as_posix()
            save(self.rules.home / "assets.json", self.ledger)

    def track(self, path, key):
        if path:
            self.dependencies.add(path)
        if not path or not path.is_relative_to(self.root):
            from hashlib import sha256

            key = (
                str(key)
                if not path and re.fullmatch("[a-f0-9]{32}", str(key))
                else sha256(str(key).encode()).hexdigest()
            )
            self.dependencies.add(self.root / ".viewportatlas-unresolved-guid" / key)
        return path

    def get(self, guid):
        # Unity's built-in resource files do not live in Assets or Packages.
        if not guid or guid in (
            "0" * 32,
            "0000000000000000e000000000000000",
            "0000000000000000f000000000000000",
        ):
            return None
        if guid in self.policy.aliases:
            path = self.policy.alias(
                guid, (*IMAGE_SUFFIXES, *FONT_SUFFIXES, ".asset", ".mat")
            )
            return self.track(path, guid)
        entry = self.ledger.get(guid) if isinstance(self.ledger, dict) else None
        if (
            guid not in self.paths
            and isinstance(entry, str)
            and entry.startswith(("Assets/", "Packages/"))
            and ".." not in Path(entry).parts
        ):
            p = (self.root / entry).resolve()
            meta = Path(str(p) + ".meta")
            if (
                any(p.is_relative_to(self.root / f) for f in ("Assets", "Packages"))
                and p.is_file()
                and meta.name.lower().endswith(META_SUFFIXES)
                and meta.is_file()
                and meta.resolve().is_relative_to(self.root)
            ):
                with meta.open("rb") as stream:
                    match = re.search(rb"(?m)^guid: ([a-f0-9]{32})", stream.read(512))
                if match and match[1].decode() == guid:
                    self.paths[guid] = p
        if guid not in self.paths:
            for current in self.remaining:
                if current == guid:
                    break
        return self.track(self.paths.get(guid), guid)


def apply_override(data, patch):
    fields = re.sub(r"\.Array\.data\[(\d+)\]", r".\1", patch["propertyPath"]).split(".")
    if fields[0].startswith("_"):
        return False
    for i, field in enumerate(fields):
        if isinstance(data, list) and fields[i:] == ["Array", "size"]:
            try:
                count = int(str(patch.get("value")))
            except ValueError:
                return False
            if not 0 <= count <= 4096:
                return False
            if count < len(data):
                del data[count:]
            elif count > len(data):
                prototype = data[-1] if data else None
                if (
                    prototype is not None
                    and len(str(prototype)) * (count - len(data)) > 1_000_000
                ):
                    return False
                data.extend(deepcopy(prototype) for _ in range(count - len(data)))
            return True
        if isinstance(data, list) and field.isdecimal() and int(field) < len(data):
            key = int(field)
        elif isinstance(data, dict) and field in data:
            key = field
        else:
            return False
        if i < len(fields) - 1:
            data = data[key]
    value = patch.get("value")
    previous = data[key]
    if previous is None and patch.get("objectReference", {}).get("fileID"):
        value = deepcopy(patch["objectReference"])
    elif isinstance(previous, dict):
        if "fileID" not in previous:
            return False
        value = deepcopy(patch.get("objectReference", {"fileID": 0}))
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


def remove_inherited(children, changes, warnings):
    """Prune removed subtrees in source IDs before assigning instance IDs."""
    removed = {r["fileID"] for r in changes.get("m_RemovedGameObjects") or []}
    components = {r["fileID"] for r in changes.get("m_RemovedComponents") or []}
    if not (removed or components):
        return
    for k in removed | components:
        if k not in children:
            warnings.append(f"Unknown removal target {k}")
    transforms = {
        key: data for key, (kind, data) in children.items() if kind == "RectTransform"
    }
    pending = [
        k for k, r in transforms.items() if r["m_GameObject"]["fileID"] in removed
    ]
    gone = set()
    while pending:
        key = pending.pop()
        if key in gone or key not in transforms:
            continue
        gone.add(key)
        r = transforms[key]
        removed.add(r["m_GameObject"]["fileID"])
        pending.extend(c["fileID"] for c in r.get("m_Children") or [])
    for k, (kind, data) in list(children.items()):
        if (
            k in components
            or k in removed
            or data.get("m_GameObject", {}).get("fileID") in removed
        ):
            del children[k]
        elif kind == "GameObject" and data.get("m_Component"):
            data["m_Component"] = [
                c
                for c in data["m_Component"]
                if c.get("component", {}).get("fileID") not in components
            ]
        elif kind == "RectTransform" and data.get("m_Children"):
            data["m_Children"] = [
                c for c in data["m_Children"] if c["fileID"] not in gone
            ]


def attach_added(plain, changes, mapping, instance, warnings):
    """Added IDs are in the parent file. Resolve after all sibling instances."""
    for prop in ("m_AddedGameObjects", "m_AddedComponents"):
        for row in changes.get(prop) or []:
            target = mapping.get(
                row.get("targetCorrespondingSourceObject", {}).get("fileID")
            )
            added = row.get("addedObject", {}).get("fileID")
            parent_kind, parent = plain.get(target, (None, None))
            child_kind, child = plain.get(added, (None, None))
            note = f"Prefab instance {instance}: {prop} addedObject={added}"
            if parent is None or child is None:
                warnings.append(note + " unresolved")
                continue
            if prop == "m_AddedGameObjects":
                if (
                    parent_kind != "RectTransform"
                    or child_kind != "RectTransform"
                    or added == target
                ):
                    warnings.append(note + " expected RectTransforms")
                    continue
                field, entry = "m_Children", {"fileID": added}
                child["m_Father"] = {"fileID": target}
            else:
                if parent_kind != "GameObject" or child_kind in (
                    "GameObject",
                    "RectTransform",
                ):
                    warnings.append(note + " invalid component")
                    continue
                field, entry = "m_Component", {"component": {"fileID": added}}
                child["m_GameObject"] = {"fileID": target}
            dest = parent.get(field) or []
            if entry not in dest:
                pos = row.get("insertIndex", -1)
                dest.insert(
                    pos if isinstance(pos, int) and 0 <= pos < len(dest) else len(dest),
                    entry,
                )
                parent[field] = dest


def prefab_text(path):
    if path.stat().st_size > 32_000_000:
        raise ValueError(f"{path.name}: prefab exceeds 32 MB input budget")
    raw = path.read_bytes()
    if raw.startswith(b"version https://git-lfs.github.com/spec/v1"):
        raise ValueError(f"{path.name}: Git LFS pointer, fetch the prefab content")
    if not raw.strip():
        raise ValueError(f"{path.name}: empty prefab, restore the asset")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeError:
        text = None
    if text is None or "\x00" in text:
        raise ValueError(f"{path.name}: binary prefab, reserialize with Force Text")
    if not HEADER.search(text):
        raise ValueError(f"{path.name}: expected Unity YAML document headers")
    return text


class PrefabRecords(dict):
    """Store one unambiguous route per (source GUID, fileID) across variants."""

    def __init__(self):
        super().__init__()
        self.routes = {}

    def register(self, address, key):
        previous = self.routes.setdefault(address, key)
        if previous != key:
            self.routes[address] = None

    def resolve(self, ref):
        file_id = ref.get("fileID")
        guid = ref.get("guid")
        if guid and (guid, file_id) in self.routes:
            return self.routes[guid, file_id]
        return file_id


def final_override(data, prop):
    """Read back the typed result, including a later array shrink removing it."""
    fields = re.sub(r"\.Array\.data\[(\d+)\]", r".\1", prop).split(".")
    for i, field in enumerate(fields):
        if isinstance(data, list):
            if fields[i:] == ["Array", "size"]:
                return True, len(data)
            if not field.isdecimal() or int(field) >= len(data):
                return False, None
            data = data[int(field)]
        elif isinstance(data, dict) and field in data:
            data = data[field]
        else:
            return False, None
    return True, data


def documents(path, index, warnings, chain=(), budget=None):
    path = path.resolve()
    if not path.is_relative_to(index.root) and not any(
        path.is_relative_to(base) for base in index.policy.external
    ):
        raise ValueError("Prefab outside the Unity project or explicit resource roots")
    index.dependencies.add(path)
    if path in chain or len(chain) >= 16:
        raise ValueError("Cyclic or excessively deep prefab hierarchy")
    if budget is None:
        budget = [50000, 64_000_000, 100000]
    if len(budget) < 3:
        budget.extend([64_000_000, 100000])
    budget[1] -= path.stat().st_size
    if budget[1] < 0:
        raise ValueError(f"{path.name}: cumulative prefab byte budget exceeded")
    meta = path.with_name(path.name + ".meta")
    source = (
        path.relative_to(index.root).as_posix()
        if path.is_relative_to(index.root)
        else path.name
    )
    if meta.is_file() and not meta.is_symlink():
        with meta.open("rb") as handle:
            match = re.search(rb"(?m)^guid: ([a-f0-9]{32})", handle.read(512))
        if match:
            source = match[1].decode()
    text = prefab_text(path)
    if text.count("--- !u!") > budget[0]:
        raise ValueError("Prefab expansion exceeds object budget")
    parts = HEADER.split(text)
    additions = []
    seen = set()
    plain, instances, aliases = PrefabRecords(), {}, {}
    for i in range(1, len(parts), 3):
        budget[0] -= 1
        if budget[0] < 0:
            raise ValueError("Prefab expansion exceeds object budget")
        key = int(parts[i])
        if key in seen:
            raise ValueError(f"{path.name}: duplicate prefab fileID {key}")
        seen.add(key)
        try:
            block = parts[i + 2]
            if any(ch in block for ch in ("&", "*")) and re.search(
                r"[&*][^\s,\]}]", block
            ):
                # Unity references use fileID, never YAML aliases. Check tokens to
                # avoid rejecting quoted strings containing literal ampersands.
                if any(
                    isinstance(token, (yaml.tokens.AliasToken, yaml.tokens.AnchorToken))
                    for token in yaml.scan(block, Loader=LOADER)
                ):
                    raise ValueError("Unexpected YAML alias")
            ((kind, data),) = index.parse_block(block).items()
            if not isinstance(data, dict):
                raise ValueError
        except (
            yaml.YAMLError,
            TypeError,
            ValueError,
            AttributeError,
            RecursionError,
        ) as exc:
            raise ValueError(
                f"{path.name}: malformed Unity YAML at fileID {key}"
            ) from exc
        data.pop("_overrides", None)
        data.pop("_overrideHistory", None)
        if parts[i + 1]:
            if not all(
                isinstance(data.get(field), dict)
                and type(data[field].get("fileID")) is int
                for field in ("m_PrefabInstance", "m_CorrespondingSourceObject")
            ):
                raise ValueError(
                    f"{path.name}: invalid stripped reference at fileID {key}"
                )
            aliases.setdefault(data["m_PrefabInstance"]["fileID"], {})[
                data["m_CorrespondingSourceObject"]["fileID"]
            ] = key
        elif kind == "PrefabInstance":
            mods = data.get("m_Modification")
            if not isinstance(data.get("m_SourcePrefab"), dict) or not isinstance(
                mods, dict
            ):
                raise ValueError(f"{path.name}: malformed PrefabInstance {key}")
            rows = mods.get("m_Modifications") or []
            if not isinstance(rows, list) or any(
                not isinstance(row, dict)
                or not isinstance(row.get("target"), dict)
                or not isinstance(row.get("propertyPath"), str)
                for row in rows
            ):
                raise ValueError(
                    f"{path.name}: malformed overrides in PrefabInstance {key}"
                )
            budget[2] -= len(rows)
            if budget[2] < 0:
                raise ValueError(f"{path.name}: prefab override budget exceeded")
            instances[key] = data
        else:
            if kind == "Prefab" and (data.get("m_ParentPrefab") or {}).get("fileID"):
                raise ValueError(
                    f"{path.name}: legacy linked Prefab requires Force Text migration"
                )
            if kind == "GameObject":
                data["_origin"] = f"{source}#{key}"
            plain[key] = (kind, data)
    for instance, spec in instances.items():
        src = index.get(spec["m_SourcePrefab"].get("guid"))
        if not src or src.suffix.lower() != ".prefab":
            warnings.append(f"Unresolved prefab instance {instance}")
            continue
        children = documents(src, index, warnings, chain + (path,), budget)
        changes = spec["m_Modification"]
        for patch in changes.get("m_Modifications") or []:
            target = children.get(children.resolve(patch.get("target", {})))
            prop = patch.get("propertyPath", "")
            if not target or not prop or not apply_override(target[1], patch):
                warnings.append(
                    f"{src.name}: instance {instance} ignored override {prop}"
                )
            else:
                record = {
                    "instance": f"{source}#{instance}",
                    "value": patch.get("value"),
                    "reference": patch.get("objectReference"),
                }
                target[1].setdefault("_overrides", {})[prop] = record
                target[1].setdefault("_overrideHistory", []).append(
                    {"propertyPath": prop, **record}
                )
        remove_inherited(children, changes, warnings)
        mapping = {
            key: aliases.get(instance, {}).get(key, f"{instance}/{key}")
            for key in children
        }
        for address, file_id in children.routes.items():
            if file_id is None or file_id in mapping:
                plain.register(address, mapping.get(file_id))
        additions.append((changes, mapping, instance))
        for key, (kind, data) in children.items():
            if kind == "GameObject":
                for component in data.get("m_Component") or []:
                    link = component.get("component", {})
                    prev = link.get("fileID")
                    if prev in mapping:
                        link["fileID"] = mapping[prev]
                data["_origin"] = f"{source}#{instance}/" + data["_origin"]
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
                        data[field]["fileID"] = (
                            changes.get("m_TransformParent") or {}
                        ).get("fileID", 0)
            if kind == "RectTransform":
                for child in data.get("m_Children") or []:
                    old = child["fileID"]
                    child["fileID"] = mapping.get(old, f"{instance}/{old}")
            for prop, record in data.get("_overrides", {}).items():
                active, final = final_override(data, prop)
                record.update(effective=active, final=final)
            plain[mapping[key]] = (kind, data)
    for changes, mapping, instance in additions:
        attach_added(plain, changes, mapping, instance, warnings)
    if chain:
        for file_id in plain:
            if isinstance(file_id, int):
                plain.register((source, file_id), file_id)
    return plain
