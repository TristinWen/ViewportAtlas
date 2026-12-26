"""Discover project layout scripts and pin reviewed rules outside the Unity tree."""

import argparse, hashlib, json, os, re, tempfile
from pathlib import Path

SIGNALS = re.compile(
    r"\b(?:RectTransform|CanvasScaler|LayoutGroup|ILayoutController|ILayoutElement|OnRectTransformDimensionsChange|SetSizeWithCurrentAnchors|SetInsetAndSizeFromParentEdge|anchorMin|anchorMax|anchoredPosition|sizeDelta|safeArea|LayoutRebuilder|localScale)\b"
)
GUID = re.compile(r"(?m)^guid:\s*([a-f0-9]{32})\s*$")


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def load(path, default):
    return json.loads(path.read_text("utf-8-sig")) if path.is_file() else default


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, delete=False, mode="w", encoding="utf8"
    ) as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
    os.replace(stream.name, path)


class ProjectRules:
    def __init__(self, root):
        self.root = Path(root).resolve()
        key = hashlib.sha256(os.path.normcase(str(self.root)).encode()).hexdigest()[:24]
        self.home = (
            Path(os.getenv("VIEWPORTATLAS_HOME", Path.home() / ".viewportatlas"))
            / "projects"
            / key
        )
        self.path = self.home / "rules.json"
        self.rules = load(self.path, {})
        self.checked = {}
        self.candidates = load(self.home / "candidates.json", {})

    def local(self, relative):
        p = (self.root / relative).resolve()
        if (
            not any(p.is_relative_to(self.root / f) for f in ("Assets", "Packages"))
            or p.suffix != ".cs"
            or not p.is_file()
        ):
            raise ValueError("Expected C# source under Assets or Packages")
        return p

    def inspect(self, relative):
        p = self.local(relative)
        meta = Path(str(p) + ".meta")
        if not meta.is_file() or not meta.resolve().is_relative_to(self.root):
            raise ValueError("Missing project script metadata")
        match = GUID.search(meta.read_text("utf-8-sig"))
        if not match:
            raise ValueError("Invalid script metadata")
        return match[1], digest(p)

    def lookup(self, guid):
        if guid not in self.rules:
            return None
        if guid not in self.checked:
            entry = self.rules[guid]
            try:
                valid = self.inspect(entry["source"]) == (guid, entry["hash"]) and all(
                    digest(self.local(p)) == h for p, h in entry["dependencies"].items()
                )
            except (ValueError, OSError):
                valid = False
            if not valid:
                raise ValueError(
                    "Stale layout rule, review source before rendering: "
                    + entry["source"]
                )
            self.checked[guid] = entry
        return self.checked[guid]

    def register(self, specs):
        updates = {}
        for spec in specs:
            source = spec["source"]
            guid, sha = self.inspect(source)
            if guid in updates:
                raise ValueError("Duplicate script GUID")
            if spec.get("hash", sha) != sha:
                raise ValueError("Source changed after review")
            steps = spec["steps"]
            if not isinstance(steps, list) or not steps:
                raise ValueError("Expected layout steps")
            updates[guid] = dict(
                source=source,
                hash=sha,
                dependencies={
                    p: digest(self.local(p)) for p in spec.get("dependencies", [])
                },
                steps=steps,
                note=spec.get("note", ""),
            )
        self.rules.update(updates)
        save(self.path, self.rules)
        self.checked.clear()
        return {"registered": len(updates), "file": str(self.path)}

    def forget(self, guid):
        if guid not in self.rules:
            raise ValueError("Unknown registered GUID")
        del self.rules[guid]
        self.checked.pop(guid, None)
        save(self.path, self.rules)
        return {"removed": guid}

    def _host_scripts(self, hosts):
        from offline_assets import AssetIndex, documents

        index = AssetIndex(self.root)
        scripts, notes = set(), []
        for name in hosts:
            path = (self.root / name).resolve()
            if (
                not any(
                    path.is_relative_to(self.root / d) for d in ("Assets", "Packages")
                )
                or path.suffix != ".prefab"
                or not path.is_file()
            ):
                raise ValueError("Expected project host prefab")
            for kind, data in documents(path, index, notes).values():
                if kind == "MonoBehaviour":
                    scripts.add(str(data.get("m_Script", {}).get("guid")))
        return scripts, list(dict.fromkeys(notes))

    def scan(self, hosts=None):
        path = self.home / "scan.json"
        self.checked.clear()
        old = load(path, {})
        entries = {}
        changed = []
        for folder in ("Assets", "Packages"):
            for p in (self.root / folder).rglob("*.cs"):
                meta = Path(str(p) + ".meta")
                try:
                    stat = p.stat()
                    ms = meta.stat()
                except FileNotFoundError:
                    continue
                rel = p.relative_to(self.root).as_posix()
                stamp = [stat.st_mtime_ns, stat.st_size, ms.st_mtime_ns, ms.st_size]
                item = old.get(rel, {})
                if item.get("stamp") != stamp:
                    if not p.resolve().is_relative_to(
                        self.root
                    ) or not meta.resolve().is_relative_to(self.root):
                        continue
                    blob = p.read_bytes()
                    signals = sorted(
                        set(SIGNALS.findall(blob.decode("utf8", "ignore")))
                    )
                    match = GUID.search(meta.read_text("utf-8-sig", errors="replace"))
                    item = dict(
                        stamp=stamp,
                        signals=signals,
                        guid=match[1] if match else None,
                        hash=hashlib.sha256(blob).hexdigest(),
                    )
                    if signals and item["hash"] != old.get(rel, {}).get("hash"):
                        changed.append(rel)
                entries[rel] = item
        stale = []
        for guid, entry in self.rules.items():
            try:
                self.lookup(guid)
            except ValueError:
                stale.append(entry["source"])
        if old != entries:
            save(path, entries)
        self.candidates = {
            v["guid"]: p for p, v in entries.items() if v["signals"] and v["guid"]
        }
        save(self.home / "candidates.json", self.candidates)
        pending = [
            p
            for p, x in entries.items()
            if x["signals"] and x["guid"] not in self.rules
        ]
        notes = []
        if hosts:
            scripts, notes = self._host_scripts(hosts)
            relevant = {
                path for path, entry in entries.items() if entry["guid"] in scripts
            }
            for guid in scripts.intersection(self.rules):
                relevant.add(self.rules[guid]["source"])
                relevant.update(self.rules[guid]["dependencies"])
            pending = [p for p in pending if p in relevant]
            changed = [p for p in changed if p in relevant]
            stale = [p for p in stale if p in relevant]
        stale_dependencies = {}
        for entry in self.rules.values():
            if entry["source"] in stale:
                for file, expected in entry["dependencies"].items():
                    try:
                        same = digest(self.local(file)) == expected
                    except (ValueError, OSError):
                        same = False
                    if not same:
                        stale_dependencies.setdefault(entry["source"], []).append(file)
        report = self.home / "review.json"
        save(
            report,
            dict(
                stale=stale,
                changed=changed,
                pending=pending,
                dependencies=stale_dependencies,
                warnings=notes,
            ),
        )
        return dict(
            scripts=len(entries),
            changed=len(changed),
            pending=len(pending),
            registered=len(self.rules),
            stale=stale,
            dependencies=stale_dependencies,
            warnings=notes,
            report=str(report),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["scan", "register", "forget"])
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--file", type=Path)
    parser.add_argument("--guid")
    parser.add_argument("--host", action="append")
    args = parser.parse_args()
    rules = ProjectRules(args.root)
    if args.command == "forget":
        print(json.dumps(rules.forget(args.guid)))
        raise SystemExit(0)
    if args.command == "register" and (not args.file or not args.file.is_file()):
        parser.error("register requires --file")
    print(
        json.dumps(
            rules.scan(args.host)
            if args.command == "scan"
            else rules.register(load(args.file, []))
        )
    )
