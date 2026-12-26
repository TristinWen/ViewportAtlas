"""Reproducible local name and line probes. Do not print the input strings."""

import argparse
import json
from pathlib import Path

from offline_text import paint_text

NAME_CASES = {
    "empty": "",
    "short": "林然",
    "mixed": "星野Voyager_2026超长NicknameUnbrokenABCDEFGHIJKLMNOPQRSTUVWXYZ",
    "guild": "[0721]青山 · Player007",
    "newline": "小明\nSecond Line",
    "accent": "Jose\u0301_Élodie",
    "emoji": "🇨🇦👨‍👩‍👧‍👦Frost",
    "rank": "#123456 Player",
}


def probe(names, width=192, height=64, size=22, font=None):
    """Only return geometry, font identity and counts for a private list of names."""
    if not (1 <= width <= 4096 and 1 <= height <= 4096 and 1 <= size <= 512):
        raise ValueError("Invalid text probe dimensions")
    if (
        not isinstance(names, list)
        or len(names) > 512
        or not all(isinstance(name, str) for name in names)
    ):
        raise ValueError("Expected up to 512 names in a JSON list")
    rows = []
    for position, value in enumerate(names):
        node = {}
        notes = []
        data = dict(
            m_text=value,
            m_fontSize=size,
            m_HorizontalAlignment=4,
            m_isRichText=False,
            m_overflowMode=1,
        )
        paint_text(data, (width, height), 1, font, notes, "Label", diagnostics=node)
        text = node["tmp"]
        rows.append(
            dict(
                index=position,
                lines=text["lineMetrics"],
                truncated=text["truncated"],
                clippedAt=text["firstLostCluster"],
                missing=text["missingGlyphs"],
                fonts=text["fonts"],
                metricsTruncated=text["lineMetricsTruncated"],
            )
        )
    return dict(width=width, height=height, fontSize=size, rows=rows)


def compare_lines(native, offline):
    """Compare a single TMP node's native [first,last,baseline] triples with a frame."""
    lines = offline["lineMetrics"]
    pairs = []
    for unity, row in zip(native, lines):
        observed = [row.get("firstCharacter"), row.get("lastCharacter")]
        pairs.append(
            dict(
                unity=unity[:2],
                offline=observed,
                sameRange=unity[:2] == observed,
                baselineError=round(abs(unity[2] - row["baseline"]), 3),
            )
        )
    return dict(
        unityLines=len(native),
        offlineLines=len(lines),
        pairs=pairs,
        complete=not offline.get("lineMetricsTruncated") and len(native) == len(lines),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--names", type=Path, help="Private JSON list of names")
    parser.add_argument("--font")
    parser.add_argument("--width", type=int, default=192)
    parser.add_argument("--height", type=int, default=64)
    parser.add_argument("--size", type=int, default=22)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    names = (
        json.loads(args.names.read_text("utf-8-sig"))
        if args.names
        else list(NAME_CASES.values())
    )
    result = probe(names, args.width, args.height, args.size, args.font)
    if args.names and args.names.resolve() == args.output.resolve():
        raise ValueError("Probe output must differ from input")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, separators=(",", ":")), encoding="utf8")
    print(f"Measured {len(names)} labels")


if __name__ == "__main__":
    main()
