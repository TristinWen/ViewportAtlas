"""Lossless RGBA bands. Reuse independently deflated solid rows between frames."""

from functools import lru_cache
import struct
import zlib
import numpy as np

_ROW_LIMIT = 128
_MOD = 65521


def _chunk(name, data):
    crc = zlib.crc32(data, zlib.crc32(name))
    return struct.pack(">I", len(data)) + name + data + struct.pack(">I", crc)


def _block(raw):
    stream = zlib.compressobj(2, zlib.DEFLATED, -15)
    return (
        stream.compress(raw) + stream.flush(zlib.Z_FULL_FLUSH),
        zlib.adler32(raw),
        len(raw),
    )


@lru_cache(maxsize=64)
def _blank(width, height, rgba):
    return _block((b"\0" + rgba * width) * height)


def _add(adler, part, n):
    # Two Adler sums over concatenated byte strings, with initial state 1.
    a, b = adler & 65535, adler >> 16
    return ((a + (part & 65535) - 1) % _MOD) | (
        ((b + (part >> 16) + n * (a - 1)) % _MOD) << 16
    )


def encode(image, destination):
    """Use bounded independent bands on sparse frames, Pillow on continuous imagery."""
    spans = image.info.get("_atlas_bands")
    if not spans or image.mode != "RGBA" or image.width * image.height < 8192:
        image.save(destination, compress_level=2)
        return "standard"
    w, h = image.size
    color, dirty = spans
    if sum(b - a for a, b in dirty) * 2 >= h:
        image.save(destination, compress_level=2)
        return "standard"
    adler = 1
    payload = bytearray(b"\x78\x01")

    def extend(line):
        nonlocal adler
        data, checksum, length = line
        payload.extend(data)
        adler = _add(adler, checksum, length)

    pos = 0
    for y, end in [*dirty, (h, h)]:
        while pos < y:
            count = min(_ROW_LIMIT, y - pos)
            extend(_blank(w, count, color))
            pos += count
        while pos < end:
            stop = min(end, pos + _ROW_LIMIT)
            rows = np.asarray(image.crop((0, pos, w, stop))).reshape(stop - pos, 4 * w)
            record = np.empty((stop - pos, 4 * w + 1), dtype=np.uint8)
            record[:, 0] = 2
            record[0, 0] = 0
            record[0, 1:] = rows[0]
            np.subtract(rows[1:], rows[:-1], out=record[1:, 1:])
            extend(_block(memoryview(record).cast("B")))
            pos = stop
    payload.extend(b"\x03\x00" + struct.pack(">I", adler))
    header = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    destination.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", payload)
        + _chunk(b"IEND", b"")
    )
    return "sparse"


def track(image, background, dirty):
    if not background or len(background) not in (3, 4) or not dirty:
        return
    intervals = []
    for a, b in sorted(dirty):
        if intervals and intervals[-1][1] >= a:
            intervals[-1][1] = max(intervals[-1][1], b)
        else:
            intervals.append([a, b])
    image.info["_atlas_bands"] = (
        bytes(background) + (b"\xff" if len(background) == 3 else b""),
        intervals,
    )
