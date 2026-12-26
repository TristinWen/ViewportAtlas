"""Grapheme-level font selection and break opportunities for offline labels."""

import hashlib
import unicodedata
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

JOINERS = "\u00a0\u202f\u2060\ufeff\u2011"
OPENING = "（《「『【〔〈［｛“‘([{"
CLOSING = "，。、：；？！）》」』】〕〉］｝”’…,.!?;:)]}"


def clusters(text):
    """Keep combining marks, flags, variation selectors and emoji ZWJ sequences together."""
    cluster = ""
    for char in text:
        cp = ord(char)
        extend = (
            char == "\u200d"
            or cluster.endswith("\u200d")
            or unicodedata.category(char) in {"Mc", "Me", "Mn"}
            or 0x1F3FB <= cp <= 0x1F3FF
            or 0xE0020 <= cp <= 0xE007F
            or (
                0x1F1E6 <= cp <= 0x1F1FF
                and len(cluster) == 1
                and 0x1F1E6 <= ord(cluster) <= 0x1F1FF
            )
        )
        if cluster and (not extend or char == "\n" or cluster == "\n"):
            yield cluster
            cluster = ""
        cluster += char
    if cluster:
        yield cluster


def break_strength(left, right, rules):
    """0 means prohibited, 1 emergency within a word, 2 normal line break."""
    a, b = left[-1], right[0]
    if (
        a in JOINERS
        or b in JOINERS
        or a in rules.get("noEnd", OPENING)
        or b in rules.get("noStart", CLOSING)
    ):
        return 0
    if (
        a.isspace()
        or a in "-/\u200b"
        or a in rules.get("breakAfter", "")
        or b in rules.get("breakBefore", "")
    ):
        return 2
    return 1 if a.isascii() and b.isascii() else 2


class Glyph(str):
    """Keep compatibility with consumers of (text, rgba, advance) tuples."""

    def __new__(cls, value, **kwargs):
        obj = str.__new__(cls, value)
        obj.__dict__.update(kwargs)
        return obj


@lru_cache(maxsize=1024)
def _supported(font, c):
    # Pillow doesn't expose FT_Get_Char_Index. Compare the raster with .notdef
    # at a fixed size, avoiding false matches on tiny output glyphs.
    if (
        not isinstance(font, ImageFont.FreeTypeFont)
        or c.isspace()
        or unicodedata.category(c) in {"Cf", "Mn"}
    ):
        return True
    probe = _probe(font)
    if probe.getbbox(c) != probe.getbbox("\U0010ffff"):
        return True
    return bytes(probe.getmask(c)) != bytes(probe.getmask("\U0010ffff"))


@lru_cache(maxsize=16)
def _probe(font):
    return (
        font.font_variant(size=32)
        if isinstance(getattr(font, "path", None), (str, Path))
        else font
    )


def supports(font, text):
    return all(_supported(font, c) for c in text)


@lru_cache(maxsize=64)
def _hash(name, size, mtime):
    h = hashlib.sha256()
    if size > 128 * 1024 * 1024:
        return None
    with Path(name).open("rb") as stream:
        for block in iter(lambda: stream.read(128 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def describe(path):
    if not isinstance(path, (str, Path)):
        return {"file": "Pillow default", "sha256": None}
    p = Path(path)
    try:
        stat = p.stat()
        digest = _hash(str(p), stat.st_size, stat.st_mtime_ns)
    except OSError:
        digest = None
    return {"file": p.name, "sha256": digest}


def font_evidence(lines):
    """Run-length encode source and replacement decisions, without logging user text."""
    fonts = {}
    runs = []
    missing = 0
    total = 0
    previous = None
    truncated = False
    for line in lines:
        for char, _, _ in line:
            source = getattr(char, "source", None)
            absent = bool(getattr(char, "missing", False))
            missing += absent
            identity = (
                source,
                getattr(char, "face_index", 0),
                getattr(char, "origin", "inline"),
            )
            key = identity, absent
            if key != previous:
                if len(runs) >= 128:
                    truncated = True
                else:
                    if identity not in fonts:
                        fonts[identity] = dict(
                            describe(source), faceIndex=identity[1], origin=identity[2]
                        )
                    runs.append(
                        dict(
                            start=total,
                            font=list(fonts).index(identity),
                            missing=absent,
                        )
                    )
                previous = key
            total += 1
    return dict(
        fontModel="approximation"
        if any(f["origin"] != "static-atlas" for f in fonts.values()) or missing
        else "static-sdf"
        if fonts
        else "empty",
        fonts=list(fonts.values()),
        fontRuns=runs,
        fontRunsTruncated=truncated,
        missingGlyphs=missing,
        clusters=total,
    )


def shape_policy(data):
    policy = data.get("_preview_style", {}).get("shaping", {})
    if data.get("m_isRightToLeft") or data.get("m_isRightToLeftText"):
        policy = dict(policy, direction="rtl")
    return policy


def has_complex(text, policy):
    return bool(
        policy.get("direction") == "rtl"
        or any(
            unicodedata.bidirectional(c) in ("R", "AL", "AN")
            or 0x900 <= ord(c) <= 0xEFF
            for c in text
        )
    )


def shaped_line(line, warnings=None, path="", policy=None):
    """Use RAQM for homogeneous labels with explicit project direction where present."""
    if not line:
        return None
    policy = policy or {}
    text = "".join(g for g, *_ in line)
    if not has_complex(text, policy):
        return None
    glyph, fill, _ = line[0]
    face = getattr(glyph, "font", None)
    enabled = policy.get("enabled", True)
    if (
        enabled
        and getattr(face, "layout_engine", None) == ImageFont.Layout.RAQM
        and all(
            color == fill
            and getattr(g, "font", None) is face
            and not getattr(g, "missing", False)
            and not getattr(g, "atlas", None)
            and not getattr(g, "sprite", None)
            and getattr(g, "shift", 0) == 0
            for g, color, _ in line
        )
    ):
        options = {}
        if policy.get("direction") in ("ltr", "rtl"):
            options["direction"] = policy["direction"]
        if policy.get("language"):
            options["language"] = policy["language"]
        return text, face, fill, options
    if warnings is not None:
        reason = (
            "RAQM or homogeneous font run required"
            if enabled
            else "disabled by project policy"
        )
        note = f"{path}: complex text shaping unavailable ({reason})"
        if note not in warnings:
            from atlas_quality import warning

            warnings.append(warning(note, "unsupported", path, "Text"))
    return None
