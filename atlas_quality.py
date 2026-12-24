"""Report observed limitations without guessing pixel accuracy."""

from collections import Counter


def confidence(nodes, warnings):
    counts = Counter()
    for warning in warnings:
        msg = warning.lower()
        if any(t in msg for t in ("missing", "unresolved", "not found")):
            kind = "missingOrAmbiguous"
        elif any(
            t in msg
            for t in ("unsupported", "not simulated", "unhandled", "layout candidate")
        ):
            kind = "unsupported"
        elif any(t in msg for t in ("approximat", "substitut", "fallback", "shader")):
            kind = "approximate"
        else:
            kind = "other"
        counts[kind] += 1
    return dict(
        nodes=len(nodes),
        visibleGraphics=sum(
            bool(n.get("graphic")) and not n.get("hidden") for n in nodes
        ),
        warnings=dict(counts),
        needsReview=bool(warnings),
    )
