"""Content validated, per-backend suite artifacts. No pickle or project writes."""

import hashlib, json
from pathlib import Path
from project_rules import save


def key(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def screen_data(data, w, h):
    active = dict(width=w, height=h, orientation="landscape" if w >= h else "portrait")
    result = data.copy()
    if "overrides" in data:
        result["overrides"] = [
            rule
            for rule in data["overrides"]
            if all(active.get(k) == v for k, v in rule.get("when", {}).items())
        ]
    for field in ("composition", "children"):
        if field in data:
            result[field] = [screen_data(c, w, h) for c in data[field]]
    if not result.get("overrides"):
        result.pop("overrides", None)
    return result


class FrameCache:
    def __init__(self, index, force):
        self.root = index.root
        self.force = force
        self.hashes = {}
        self.resolved = {}
        self.trusted = set()
        self.quality = {}
        self.hits = dict(offline=0, unity=0, compare=0)
        here = Path(__file__).parent
        code = (
            [
                p
                for p in here.glob("*.py")
                if not p.name.startswith("test_")
                and p.name
                not in {"atlas_checks.py", "atlas_project.py", "atlas_relations.py"}
            ]
            + list(here.glob("*.cs.txt"))
            + list((here / "adapters/ugui").glob("*.cs.txt"))
        )
        code.extend(
            [
                index.rules.path,
                index.rules.home / "candidates.json",
                here / "adapters/__init__.py",
            ]
        )
        self.version = key(
            [str(self.root), [(p.name, self.digest(p)) for p in sorted(code)]]
        )
        self.packages = {}
        for f in (self.root / "Packages").glob("*/package.json"):
            if f.resolve().is_relative_to(self.root):
                self.packages[json.loads(f.read_text("utf-8-sig"))["name"]] = f.parent

    def digest(self, path):
        if path not in self.hashes:
            self.hashes[path] = (
                hashlib.sha256(path.read_bytes()).hexdigest()
                if path.is_file()
                else None
            )
        return self.hashes[path]

    def files(self, folder, kind):
        names = (
            ["diff.png", "metrics.json"]
            if kind == "compare"
            else [kind + ".png", kind + ".json"]
        )
        return [folder / name for name in names]

    def hit(self, folder, kind, signature):
        if self.force:
            return False
        try:
            stamp = json.loads((folder / (kind + ".stamp")).read_text("utf8"))
            if stamp["key"] != signature:
                return False
            for rel, digest in stamp["inputs"].items():
                # A negative lookup has no file whose digest would change on import.
                if rel.startswith(".viewportatlas-unresolved-guid/"):
                    return False
                if rel not in self.resolved:
                    self.resolved[rel] = (self.root / rel).resolve()
                p = self.resolved[rel]
                if not p.is_relative_to(self.root) or self.digest(p) != digest:
                    return False
            if [self.digest(p) for p in self.files(folder, kind)] != stamp["outputs"]:
                return False
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return False
        if kind == "offline":
            quality = stamp.get("quality")
            if not isinstance(quality, dict) or stamp.get("qualityKey") != key(
                [stamp["outputs"], quality]
            ):
                return False
            self.quality[folder] = quality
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
        stamp = dict(key=signature, inputs=resolved, outputs=outputs)
        if kind == "offline" and (owner or folder) in self.quality:
            quality = self.quality[owner or folder]
            stamp.update(quality=quality, qualityKey=key([outputs, quality]))
        save(folder / (kind + ".stamp"), stamp)
