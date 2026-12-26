"""Reject project writes, linked artifact trees and unbounded frame plans."""

from pathlib import Path
import os


def protect(root, target, tree=False):
    root = Path(root).resolve()
    target = Path(target)
    dest = target.resolve()
    protected = ("Assets", "Packages", "ProjectSettings", ".git")
    if any(dest.is_relative_to(root / name) for name in protected):
        raise ValueError("Keep outputs outside Assets, Packages and ProjectSettings")
    if tree and root.is_relative_to(dest):
        raise ValueError("Choose a dedicated output directory")
    if target.is_symlink() or (target.is_file() and target.stat().st_nlink > 1):
        raise ValueError("Linked output refused")
    if tree and dest.exists():
        # A DirEntry stat avoids resolving every full pathname. On Windows
        # reparse points include junctions, and lstat is needed for link counts.
        stack = [dest]
        while stack:
            with os.scandir(stack.pop()) as entries:
                for child in entries:
                    if child.is_symlink():
                        raise ValueError("Linked artifact refused")
                    st = (
                        os.lstat(child.path)
                        if os.name == "nt"
                        else child.stat(follow_symlinks=False)
                    )
                    if getattr(st, "st_file_attributes", 0) & 0x400:
                        raise ValueError("Linked artifact refused")
                    if child.is_dir(follow_symlinks=False):
                        stack.append(child.path)
                    elif st.st_nlink > 1:
                        raise ValueError("Linked artifact refused")
    return dest


def budget(count, sizes):
    if (
        count * len(sizes) > 4096
        or count * sum(w * h for w, h in sizes) > 4_000_000_000
    ):
        raise ValueError("Frame budget exceeded. Split the suite or reduce resolutions")
