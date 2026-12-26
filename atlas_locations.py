"""Resolve optional source locations from the selected frame's dependency index."""

import re
from pathlib import Path


def locator(root, dependencies, target):
    allowed = {}
    root = Path(root).resolve()
    lines = {}
    for rel, frames in dependencies.items():
        if target not in frames or not rel.lower().endswith(".prefab"):
            continue
        file = (root / rel).resolve()
        if not file.is_relative_to(root) or not file.is_file():
            continue
        allowed[file.relative_to(root).as_posix()] = file
        meta = file.with_name(file.name + ".meta")
        if (
            meta.is_file()
            and not meta.is_symlink()
            and meta.resolve().is_relative_to(root)
        ):
            with meta.open("rb") as stream:
                guid = re.search(rb"(?m)^guid: ([a-f0-9]{32})", stream.read(512))
            if guid:
                tag = guid[1].decode()
                if tag in allowed and allowed[tag] != file:
                    allowed[tag] = None
                else:
                    allowed[tag] = file

    def lookup(identity):
        chain = []
        for source, file_id in re.findall(r"(.+?)#(-?\d+)(?:/|$)", identity):
            node = dict(fileID=file_id)
            file = allowed.get(source)
            if file:
                node["prefab"] = file.relative_to(root).as_posix()
                if file not in lines:
                    lines[file] = {}
                    if file.stat().st_size <= 32 * 1024 * 1024:
                        with file.open("rb") as stream:
                            for n, line in enumerate(stream, 1):
                                if match := re.match(
                                    rb"^--- !u!(\d+) &(-?\d+)\b", line
                                ):
                                    lines[file][match[2].decode()] = dict(
                                        line=n, classID=int(match[1])
                                    )
                node.update(lines[file].get(file_id, {}))
            if "line" not in node:
                node["unknown"] = True
            chain.append(node)
        return chain

    return lookup
