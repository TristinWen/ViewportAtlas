"""Stage frame replacements next to the destination, under an OS process lock."""

from contextlib import contextmanager, nullcontext
import shutil, json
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
        self.resumed = 0
        self.retry = output / ".atlas-resume"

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

    def checkpoint(self):
        for folder, stage in self.changed.items():
            retry = self.retry / folder.relative_to(self.output)
            for kind in ("offline", "unity"):
                if not (stage / (kind + ".stamp")).is_file():
                    continue
                retry.mkdir(exist_ok=True, parents=True)
                for ext in ("png", "json", "stamp"):
                    file = stage / (kind + "." + ext)
                    if file.is_file():
                        os.replace(file, retry / file.name)

    def recover(self, cache, folder, kind, signature):
        retry = self.retry / folder.relative_to(self.output)
        if cache.force or not retry.is_dir() or not cache.hit(retry, kind, signature):
            return False
        dest = self.stage(folder)
        for src in [*cache.files(retry, kind), retry / (kind + ".stamp")]:
            shutil.copy2(src, dest / src.name)
        if kind == "offline":
            cache.quality[folder] = cache.quality[retry]
        self.resumed += 1
        return True

    def retire(self, rows):
        if not self.retry.is_dir():
            return
        from project_rules import digest

        for row in rows:
            folder = self.retry / row["case"] / f"{row['width']}x{row['height']}"
            for kind in ("offline", "unity"):
                stamp = folder / (kind + ".stamp")
                if not stamp.is_file():
                    continue
                try:
                    outputs = json.loads(stamp.read_bytes())["outputs"]
                    files = [folder / (kind + "." + ext) for ext in ("png", "json")][
                        -len(outputs) :
                    ]
                    if [digest(p) for p in files] != outputs:
                        continue
                    for p in files:
                        p.unlink()
                    stamp.unlink()
                except (OSError, ValueError, KeyError, TypeError):
                    continue

    def publish(self, rows, partial=False):
        records = []
        moved = []
        try:
            for folder, stage in self.changed.items():
                if not folder.exists() and not folder.is_symlink():
                    # A newly published frame has no prior files to merge or preserve.
                    # Stage and destination always live on the same volume.
                    folder.parent.mkdir(exist_ok=True, parents=True)
                    if (
                        not folder.resolve().is_relative_to(self.output)
                        or not stage.resolve().is_relative_to(self.output)
                        or stage.is_symlink()
                    ):
                        raise ValueError("Unsafe frame publication")
                    try:
                        os.rename(stage, folder)
                    except PermissionError:
                        # Directory moves can be held open by desktop indexers.
                        pass
                    else:
                        moved.append((folder, stage))
                        continue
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
            for folder, stage in reversed(moved):
                os.rename(folder, stage)
            raise

    def close(self):
        if self.tmp:
            self.tmp.cleanup()


@contextmanager
def transaction(root, output, locked=False):
    output = protect(root, output, tree=not locked)
    with nullcontext() if locked else exclusive(output):
        frames = Frames(output)
        try:
            yield frames
        except BaseException:
            frames.checkpoint()
            raise
        finally:
            frames.close()
