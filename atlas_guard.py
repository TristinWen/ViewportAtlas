"""Reject project writes, linked artifact trees and unbounded frame plans."""

from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import os
import stat

# Valid only for an already audited tree while its exclusive lock is held.
# Separate commands, different outputs and newly addressed files never inherit
# permission from an on-disk cache.
_owner = ContextVar("atlas_checked_output", default=None)


def _scan(directory):
    stack = [os.fspath(directory)]
    while stack:
        with os.scandir(stack.pop()) as entries:
            for entry in entries:
                # Directory metadata is already supplied by FindFirstFile on
                # Windows. A file still needs lstat for the real link count.
                if os.name == "nt" and not entry.is_dir(follow_symlinks=False):
                    info = os.lstat(entry.path)
                else:
                    info = entry.stat(follow_symlinks=False)
                if (stat.S_ISLNK(info.st_mode)
                        or getattr(info,"st_file_attributes",0) & 0x400):
                    raise ValueError("Linked artifact refused")
                if stat.S_ISDIR(info.st_mode):
                    stack.append(entry.path)
                elif not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
                    raise ValueError("Linked artifact refused")


@contextmanager
def protected_output(root, target, exclusive):
    """Validate the root before opening a lock and audit children once inside it."""
    project = Path(root).resolve()
    dest = protect(project,target)
    if project.is_relative_to(dest):
        raise ValueError("Choose a dedicated output directory")
    with exclusive(dest):
        if protect(project,target,tree=True) != dest:
            raise ValueError("Output changed while acquiring lock")
        marker = _owner.set((project,dest))
        try:
            yield dest
        finally:
            _owner.reset(marker)



def protect(root, target, tree=False):
    root = Path(root).resolve()
    target = Path(target)
    dest = target.resolve()
    protected = ("Assets", "Packages", "ProjectSettings", ".git")
    if any(dest.is_relative_to(root / name) for name in protected):
        raise ValueError("Keep outputs outside Assets, Packages and ProjectSettings")
    if tree and root.is_relative_to(dest):
        raise ValueError("Choose a dedicated output directory")
    try:
        info=target.lstat()
    except FileNotFoundError:
        info=None
    if info is not None:
        if (stat.S_ISLNK(info.st_mode)
                or getattr(info,"st_file_attributes",0) & 0x400
                or (not stat.S_ISDIR(info.st_mode) and info.st_nlink>1)):
            raise ValueError("Linked output refused")
        if tree and _owner.get()!=(root,dest):
            _scan(dest)
    return dest


def budget(count, sizes):
    if (
        count * len(sizes) > 4096
        or count * sum(w * h for w, h in sizes) > 4_000_000_000
    ):
        raise ValueError("Frame budget exceeded. Split the suite or reduce resolutions")
