"""Retain the current set of generated visuals without globbing user directories."""

from pathlib import Path
import hashlib, json, os
from project_rules import save


def retain(directory, channel, files):
    root = Path(directory).resolve()
    key = hashlib.sha256(os.path.normcase(str(root)).encode()).hexdigest()
    home = Path(os.environ.get("VIEWPORTATLAS_HOME", Path.home() / ".viewportatlas"))
    ledger = home / "outputs" / key / (channel + ".json")

    def visual(path):
        return (
            path.suffix.lower() in {".png", ".jpg", ".jpeg", ".html"}
            and path.is_file()
            and not path.is_symlink()
            and path.resolve() == path
            and path.is_relative_to(root)
        )

    def signature(path):
        stat = path.stat()
        return [stat.st_size, stat.st_mtime_ns, stat.st_ino]

    current = {}
    for file in files:
        path = Path(file).absolute()
        if visual(path):
            current[path.relative_to(root).as_posix()] = signature(path)
    previous = json.loads(ledger.read_text("utf8")) if ledger.is_file() else {}
    for name, stamp in previous.items():
        if name in current:
            continue
        path = root / name
        if visual(path) and signature(path) == stamp:
            path.unlink()
    save(ledger, current)
