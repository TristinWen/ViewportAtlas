"""Legacy report profiles. Reading a profile never requires a packaged README."""

from collections.abc import Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
import hashlib
import json


ROOT = Path(__file__).resolve().parent
_CURRENT = ContextVar("viewportatlas_profile", default=None)


@dataclass(frozen=True)
class Profile:
    name: str
    reference: tuple
    screens: tuple
    guide: str
    text: str

    @property
    def sizes(self):
        return {str(i): [w, h] for i, (_, w, h, _) in enumerate(self.screens)}

    @property
    def names(self):
        return [name for name, _, _, _ in self.screens]

    @property
    def active(self):
        modes = {"portrait": 0, "landscape": 1, "widePortrait": 2}
        signature = json.dumps([self.name, self.reference, self.screens]).encode()
        return dict(
            profile=self.name,
            guide=self.guide,
            text=self.text,
            ref=list(self.reference),
            variants=[modes[mode] for _, _, _, mode in self.screens],
            labels=[f"{label} · {w} × {h}" for label, w, h, _ in self.screens],
            signature=hashlib.sha256(signature).hexdigest()[:16],
        )


def read_profile(profile=None, guide=None, *, root=None, file=None, include_guide=True):
    folder = Path(root) if root else ROOT
    config = json.loads(
        (file or folder / "settings.json").read_text(encoding="utf-8-sig")
    )
    name = profile or config["profile"]
    screens = config["profiles"].get(name)
    if not screens:
        raise ValueError(f"未知或空方案 {name}，可选 {list(config['profiles'])}")
    reference = config["reference"]
    if (
        len(reference) != 2
        or not all(type(n) is int and 0 < n <= 16384 for n in reference)
        or reference[0] > reference[1]
    ):
        raise ValueError("reference 应为竖屏设计尺寸")
    for label, w, h, mode in screens:
        if (
            not isinstance(label, str)
            or not label.strip()
            or mode not in ("portrait", "landscape", "widePortrait")
            or not all(type(n) is int and 0 < n <= 16384 for n in (w, h))
            or (w > h) != (mode == "landscape")
        ):
            raise ValueError(f"分辨率或布局无效 {label} {w}x{h} {mode}")
    doc = folder / (guide or config.get("guide") or "")
    available = include_guide and doc.suffix.lower() == ".md" and doc.is_file()
    if guide and not available:
        raise ValueError(f"执行文档不存在 {doc}")
    return Profile(
        name,
        tuple(reference),
        tuple(map(tuple, screens)),
        doc.name if available else "",
        doc.read_text(encoding="utf-8-sig") if available else "",
    )


def configure(profile=None, guide=None):
    value = read_profile(profile, guide)
    _CURRENT.set(value)
    return value


def current():
    return _CURRENT.get() or configure()


@contextmanager
def using_profile(profile):
    token = _CURRENT.set(profile)
    try:
        yield profile
    finally:
        _CURRENT.reset(token)


class _ProfileMap(Mapping):
    def __init__(self, field):
        self.field = field

    def __getitem__(self, key):
        return getattr(current(), self.field)[key]

    def __iter__(self):
        return iter(getattr(current(), self.field))

    def __len__(self):
        return len(getattr(current(), self.field))

    def copy(self):
        return getattr(current(), self.field)


class _Names(Sequence):
    def __getitem__(self, key):
        return current().names[key]

    def __len__(self):
        return len(current().screens)


# Imported-by-value names continue to resolve against the current task's profile.
SIZES = _ProfileMap("sizes")
ACTIVE = _ProfileMap("active")
NAMES = _Names()


def selection(profile=None):
    template = (ROOT / "selection.html.in").read_text(encoding="utf8")
    settings = (profile or current()).active
    return template.replace("__CONFIG__", json.dumps(settings).replace("<", r"\u003c"))


def options(parser):
    parser.add_argument("--profile", help="settings.json 中的分辨率方案")
    parser.add_argument("--guide", help="随报告和 ZIP 分发的 Markdown 执行文档")
    parser.add_argument("--adapter", choices=["auto", "ugui", "libra"], default="ugui")
    parser.add_argument("--root", help="Unity project root")
    parser.add_argument("--config", help="Optional generic UGUI JSON overrides")
    args = parser.parse_args()
    profile = configure(args.profile, args.guide)
    print(profile.name, profile.active["labels"], profile.guide)
    return args
