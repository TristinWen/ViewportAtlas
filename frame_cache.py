"""Content validated, per-backend suite artifacts. No pickle or project writes."""

import hashlib, json, os, platform, time
from collections import Counter
from PIL import __version__ as pillow, features
from importlib.metadata import version
from pathlib import Path
from project_rules import save


def key(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def screen_data(data, w, h, device=None):
    from atlas_devices import matches

    result = data.copy()
    if "overrides" in data:
        result["overrides"] = [
            rule
            for rule in data["overrides"]
            if matches(rule.get("when", {}), w, h, device)
        ]
    for field in ("composition", "children"):
        if field in data:
            result[field] = [screen_data(c, w, h, device) for c in data[field]]
    if not result.get("overrides"):
        result.pop("overrides", None)
    return result


class FrameCache:
    def __init__(self, index, force):
        self.root = index.root
        self.index = index
        self.records = None
        self.staged = {}
        self.force = force
        self.geometry = False
        self.hashes = {}
        self.resolved = {}
        self.trusted = set()
        self.quality = {}
        self.hits = dict(offline=0, unity=0, compare=0)
        here = Path(__file__).parent
        self.reasons = Counter()
        self.first_miss = {}
        self.bytes_read = 0
        self.hash_seconds = 0
        self.quality_code = self.digest(here / "atlas_quality.py")
        self.proofs = {}
        self.dependents = {}
        self.project = key(os.path.normcase(str(self.root)))[:20]
        self.environment = dict(
            platform=platform.system(),
            pillow=pillow,
            numpy=version("numpy"),
            fontEngine=features.version("freetype2"),
            raqm=features.version("raqm"),
        )
        common = [
            here / x
            for x in (
                "composition_plan.py",
                "atlas_devices.py",
                "atlas_scenarios.py",
                "frame_cache.py",
            )
        ]
        offline = [
            *here.glob("offline_*.py"),
            here / "atlas_png.py",
            index.rules.path,
            index.rules.home / "candidates.json",
            index.rules.home / "assets.local.json",
            here / "project_rules.py",
            here / "layout_rules.py",
        ]
        live = [
            *here.glob("*.cs.txt"),
            *(here / "adapters/ugui").glob("*.cs.txt"),
            here / "adapters/__init__.py",
            here / "native_batch.py",
            here / "unity_capture.py",
        ]

        def fingerprint(files, env):
            return key(
                [self.project, env, [(f.name, self.digest(f)) for f in sorted(files)]]
            )

        from offline_text import font_for
        from offline_glyphs import describe

        self.environment["fallbackFonts"] = [
            describe(getattr(font_for(16, bold, None), "path", None))
            for bold in (False, True)
        ]
        # Read the editor's own descriptor. Never follow an executable path
        # supplied by an untrusted checkout or start Unity to populate it.
        self.editor = dict(
            system=platform.system(),
            override=os.getenv("VIEWPORTATLAS_EDITOR_SIGNATURE", ""),
        )
        instance = self.root / "Library/EditorInstance.json"
        try:
            if (
                instance.resolve().is_relative_to(self.root)
                and instance.stat().st_size < 16384
            ):
                info = json.loads(instance.read_bytes())
                self.editor.update(
                    version=info.get("version"), installation=key(info.get("app_path"))
                )
        except (OSError, ValueError, AttributeError):
            pass
        self.editor["projectVersion"] = self.digest(
            self.root / "ProjectSettings/ProjectVersion.txt"
        )
        self.engines = dict(
            offline=fingerprint(common + offline, self.environment),
            unity=fingerprint(
                common + live,
                self.editor,
            ),
            compare=fingerprint(
                [here / "compare_ui.py", here / "atlas_reference.py"],
                [pillow, version("numpy")],
            ),
        )
        self.version = self.project
        self.packages = {}
        for f in (self.root / "Packages").glob("*/package.json"):
            if f.resolve().is_relative_to(self.root):
                self.packages[json.loads(f.read_text("utf-8-sig"))["name"]] = f.parent

    def digest(self, path):
        if path not in self.hashes:
            start = time.perf_counter()
            if path.is_file():
                h = hashlib.sha256()
                with path.open("rb") as f:
                    for block in iter(lambda: f.read(262144), b""):
                        h.update(block)
                        self.bytes_read += len(block)
                self.hashes[path] = h.hexdigest()
            else:
                self.hashes[path] = None
            self.hash_seconds += time.perf_counter() - start
        return self.hashes[path]

    def files(self, folder, kind):
        if kind == "offline" and self.geometry:
            return [folder / "offline.json"]
        names = (
            ["diff.png", "metrics.json"]
            if kind == "compare"
            else [kind + ".png", kind + ".json"]
        )
        return [folder / name for name in names]

    def record(self, folder, kind, stamp):
        frame = (folder.parent.name, folder.name)
        if kind == "offline":
            self.proofs[frame] = stamp["outputs"]
        for rel in stamp["inputs"]:
            self.dependents.setdefault(rel, set()).add("/".join(frame))

    def hit(self, folder, kind, signature):
        def miss(reason, detail=None):
            self.reasons[kind + "." + reason] += 1
            self.first_miss.setdefault(
                kind, [folder.parent.name, folder.name, reason, detail]
            )
            return False

        if self.force:
            return miss("forced")
        try:
            file = folder / (kind + ".stamp")
            stamp = (
                self.records.read(file)
                if self.records
                else json.loads(file.read_bytes())
            )
            if stamp.get("engine") != self.engines[kind]:
                return miss("engine")
            if stamp["key"] != signature:
                return miss("parameters")
            for rel, digest in stamp["inputs"].items():
                if rel.startswith(".viewportatlas-unresolved-guid/"):
                    guid = rel.partition("/")[2]
                    if len(guid) != 32 or self.index.get(guid) is not None:
                        return miss("unresolved", rel)
                    continue
                if rel not in self.resolved:
                    self.resolved[rel] = (self.root / rel).resolve()
                p = self.resolved[rel]
                if not p.is_relative_to(self.root) or self.digest(p) != digest:
                    return miss("dependency", rel)
            outputs = [self.digest(p) for p in self.files(folder, kind)]
            if outputs != stamp["outputs"] or None in outputs:
                return miss("artifacts")
            if kind == "offline":
                quality = stamp.get("quality")
                if not isinstance(quality, dict) or stamp.get("qualityKey") != key(
                    [outputs, quality]
                ):
                    return miss("quality")
                if stamp.get("qualityCode") != self.quality_code:
                    from atlas_quality import confidence

                    data = json.loads((folder / "offline.json").read_bytes())
                    quality = confidence(data["nodes"], data["warnings"])
                self.quality[folder] = quality
            self.record(folder, kind, stamp)
        except FileNotFoundError:
            return miss("absent")
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return miss("invalid")
        self.hits[kind] += 1
        return True

    def store(self, folder, kind, signature, paths=(), native=None, owner=None):
        deps = set(paths)
        if native and native.is_file():
            for line in native.read_text("utf-8-sig").splitlines():
                p = Path(line)
                if (
                    len(p.parts) >= 2
                    and p.parts[0] == "Packages"
                    and p.parts[1] in self.packages
                ):
                    p = self.packages[p.parts[1]].joinpath(*p.parts[2:])
                else:
                    p = self.root / p
                if p.resolve().is_relative_to(self.root) and p.is_file():
                    deps.add(p.resolve())
        resolved = {}
        for p in deps:
            if not p.is_relative_to(self.root):
                continue
            if p.parent == self.root / ".viewportatlas-unresolved-guid":
                resolved[p.relative_to(self.root).as_posix()] = None
                continue
            for asset in (p, Path(str(p) + ".meta")):
                if asset in self.trusted or asset.resolve().is_relative_to(self.root):
                    self.trusted.add(asset)
                    resolved[asset.relative_to(self.root).as_posix()] = self.digest(
                        asset
                    )
        outputs = []
        for p in self.files(folder, kind):
            self.hashes.pop(p, None)
            outputs.append(self.digest(p))
        stamp = dict(
            engine=self.engines[kind], key=signature, inputs=resolved, outputs=outputs
        )
        self.record(owner or folder, kind, stamp)
        if kind == "offline" and (owner or folder) in self.quality:
            quality = self.quality[owner or folder]
            stamp.update(
                qualityCode=self.quality_code,
                quality=quality,
                qualityKey=key([outputs, quality]),
            )
        save(folder / (kind + ".stamp"), stamp)
        if self.records and self.records.enabled:
            self.staged[(folder.parent.name, folder.name, kind)] = stamp
