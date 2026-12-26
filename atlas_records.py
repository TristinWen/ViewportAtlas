"""Bounded, disposable read-through index for suites with many tiny JSON files."""

import json, os, hashlib, tempfile


def _version(path):
    info = path.stat()
    return [info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino]


class Records:
    def __init__(self, output, channel, count):
        self.output = output
        self.path = output / (".atlas-" + channel + ".json")
        self.limit = 32 * 1024 * 1024
        self.enabled = count >= 32 and os.getenv("VIEWPORTATLAS_STRICT_CACHE") != "1"
        self.entries = {}
        self.modified = False
        self.used = 0
        self.hits = 0
        if (
            self.enabled
            and self.path.exists()
            and self.path.stat().st_size <= self.limit
        ):
            try:
                content = self.path.read_bytes()
                digest, raw = content.split(b"\n", 1)
                if hashlib.sha256(raw).hexdigest().encode() == digest:
                    data = json.loads(raw)
                    if isinstance(data, dict):
                        self.entries = data
                        self.used = len(content)
            except (OSError, ValueError):
                pass

    def remember(self, path, value):
        if not self.enabled:
            return
        rel = path.relative_to(self.output).as_posix()
        raw = json.dumps(value, separators=(",", ":"), ensure_ascii=False)
        self.used += len(raw.encode())
        if self.used > self.limit:
            self.entries.clear()
            self.enabled = False
            return
        self.entries[rel] = [_version(path), raw]
        self.modified = True

    def read(self, path):
        if self.enabled:
            rel = path.relative_to(self.output).as_posix()
            entry = self.entries.get(rel)
            if (
                isinstance(entry, list)
                and len(entry) == 2
                and entry[0] == _version(path)
                and isinstance(entry[1], str)
            ):
                self.hits += 1
                return json.loads(entry[1])
        value = json.loads(path.read_bytes())
        self.remember(path, value)
        return value

    def write(self, path, value):
        from project_rules import save

        save(path, value)
        self.remember(path, value)

    def flush(self):
        if not self.enabled or not self.modified:
            return
        raw = json.dumps(
            self.entries, ensure_ascii=False, separators=(",", ":")
        ).encode()
        if len(raw) > self.limit - 65:
            return
        with tempfile.NamedTemporaryFile(dir=self.output, delete=False) as f:
            f.write(hashlib.sha256(raw).hexdigest().encode() + b"\n" + raw)
        os.replace(f.name, self.path)
