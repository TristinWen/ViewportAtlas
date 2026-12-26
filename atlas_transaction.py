"""Stage frame replacements next to the destination, under an OS process lock."""

from contextlib import contextmanager
from pathlib import Path
import os
import tempfile

from atlas_guard import protect
from project_rules import save


@contextmanager
def exclusive(output):
    output.mkdir(parents=True, exist_ok=True)
    lock = output / ".atlas.lock"
    if lock.is_symlink() or (lock.exists() and lock.stat().st_nlink != 1):
        raise ValueError("Unsafe output lock")
    with lock.open("a+b") as f:
        try:
            if os.name == "nt":
                import msvcrt

                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("Output already in use") from exc
        yield


class Frames:
    """Publish only a complete suite. Keep old paths valid throughout rendering."""

    def __init__(self, output):
        self.output = output
        self.changed = {}
        self.tmp = None

    def stage(self, folder):
        if self.tmp is None:
            self.tmp = tempfile.TemporaryDirectory(dir=self.output, prefix=".frames-")
        dest = Path(self.tmp.name) / folder.relative_to(self.output)
        dest.mkdir(parents=True, exist_ok=True)
        self.changed[folder] = dest
        return dest

    def source(self, folder, name):
        staged = self.changed.get(folder)
        if staged and (staged / name).is_file():
            return staged / name
        return folder / name

    def publish(self, rows, partial=False):
        records = []
        try:
            for folder, stage in self.changed.items():
                folder.mkdir(exist_ok=True, parents=True)
                for src in list(stage.iterdir()):
                    target = folder / src.name
                    if not src.is_file() or (partial and target.exists()):
                        continue
                    backup = None
                    if target.exists():
                        if not target.is_file():
                            raise ValueError("Invalid artifact destination")
                        backup = stage / ".old" / src.name
                        backup.parent.mkdir(exist_ok=True)
                        os.replace(target, backup)
                    records.append((target, backup))
                    os.replace(src, target)
            if not partial:
                save(self.output / "suite.json", rows)
        except BaseException:
            for target, backup in reversed(records):
                if backup is not None:
                    os.replace(backup, target)
                else:
                    target.unlink(missing_ok=True)
            raise

    def close(self):
        if self.tmp:
            self.tmp.cleanup()


@contextmanager
def transaction(root, output):
    output = protect(root, output, tree=True)
    with exclusive(output):
        frames = Frames(output)
        try:
            yield frames
        finally:
            frames.close()
