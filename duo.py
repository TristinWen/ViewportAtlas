"""Project-scoped helpers for legacy command entry points."""

from collections.abc import MutableMapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import json
from pathlib import Path
import subprocess
from PIL import Image, ImageStat

from settings import SIZES, current, using_profile

HERE = Path(__file__).resolve().parent
_PROJECTS = ContextVar("viewportatlas_projects", default=())


@dataclass(frozen=True)
class ProjectContext:
    projects: tuple
    profile: object

    @classmethod
    def from_projects(cls, projects, profile=None):
        return cls(
            tuple((key, Path(root).resolve()) for key, root in projects.items()),
            profile or current(),
        )

    @contextmanager
    def activate(self):
        token = _PROJECTS.set(self.projects)
        try:
            with using_profile(self.profile):
                yield self
        finally:
            _PROJECTS.reset(token)


class _Projects(MutableMapping):
    """Copy-on-write map for older callers that import PROJECTS directly."""

    def __getitem__(self, key):
        return dict(_PROJECTS.get())[key]

    def __iter__(self):
        return iter(dict(_PROJECTS.get()))

    def __len__(self):
        return len(_PROJECTS.get())

    def __setitem__(self, key, value):
        _PROJECTS.set(tuple((dict(_PROJECTS.get()) | {key: value}).items()))

    def __delitem__(self, key):
        updated = dict(_PROJECTS.get())
        del updated[key]
        _PROJECTS.set(tuple(updated.items()))

    def replace(self, context):
        _PROJECTS.set(context.projects)

    def copy(self):
        return dict(_PROJECTS.get())


PROJECTS = _Projects()


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def call(project, *args, context=None):
    projects = dict(context.projects) if context else PROJECTS
    p = subprocess.run(
        ["uloop", "--project-path", str(projects[project]), *map(str, args)],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=50,
    )
    if p.returncode:
        raise RuntimeError((p.stderr or p.stdout)[:900])
    result = json.loads(p.stdout)
    if result.get("Success") is False or result.get("TimedOut"):
        raise RuntimeError(
            str(result.get("ErrorMessage") or result.get("Message") or result)[:900]
        )
    return result


def image_gate(path, key, slot=None, *, context=None):
    sizes = context.profile.sizes if context else SIZES
    with Image.open(path) as im:
        if list(im.size) != sizes[key]:
            raise RuntimeError("截图像素尺寸不符")

        def check(region):
            sample = region.convert("RGB").resize((96, 96))
            if (
                max(ImageStat.Stat(sample).stddev) < 4
                or sample.convert("L").entropy() < 0.45
            ):
                raise RuntimeError("空图或画面信息过少")

        check(im)
        if slot:
            x, y, a, b = map(round, slot)
            box = max(0, x), max(0, y), min(im.width, a), min(im.height, b)
            if box[2] - box[0] < 16 or box[3] - box[1] < 16:
                raise RuntimeError("模型区域不在可见范围")
            check(im.crop(box))
