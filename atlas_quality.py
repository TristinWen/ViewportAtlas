"""Evidence-based comparison limits, with backwards-compatible string warnings."""

from collections import Counter
from fnmatch import fnmatchcase

AXES = ("geometry", "content", "visibility", "interaction", "appearance")
# Classification for stable diagnostic codes takes precedence over legacy wording.
DIAGNOSTICS = {
    "texture-unresolved": ("missingOrAmbiguous", "blocking", ("appearance",)),
    "layout-candidate": (
        "unsupported",
        "uncertain",
        ("geometry", "visibility", "interaction"),
    ),
    "script-unknown": ("unsupported", "uncertain", ("interaction",)),
    "child-missing": ("missingOrAmbiguous", "blocking", AXES),
    "rotation-unsupported": (
        "unsupported",
        "uncertain",
        ("geometry", "visibility", "appearance"),
    ),
    "font-fallback": ("approximate", "local", ("content", "appearance")),
    "text-overflow": ("approximate", "risk", ("content", "visibility")),
    "missing-glyph": ("missingOrAmbiguous", "blocking", ("content", "appearance")),
    "unsupported": ("unsupported", "uncertain", ("appearance",)),
    "approximation": ("approximate", "local", ("appearance",)),
    "unknown": ("other", "uncertain", ()),
}


class Diagnostic(str):
    """Behaves as the original string in v1 warning streams."""


def warning(message, code, path=None, component=None, region=None):
    result = Diagnostic(message)
    result.details = dict(code=code, path=path, component=component, region=region)
    return result


def _legacy(text):
    msg = text.lower()
    for code, fragments in (
        ("text-overflow", ("text exceeds rect", "overflow truncated", "text overflow")),
        ("layout-candidate", ("layout candidate",)),
        ("script-unknown", ("unhandled script",)),
        ("child-missing", ("unresolved child", "missing prefab")),
        ("missing-glyph", ("missing glyph",)),
        ("texture-unresolved", ("missing", "unresolved", "not found")),
        ("unsupported", ("unsupported", "not simulated", "unhandled")),
        ("font-fallback", ("fallback", "substitut", "approximate text using")),
        ("approximation", ("approximat", "shader")),
    ):
        if any(t in msg for t in fragments):
            return code
    return "unknown"


def diagnostics(nodes, warnings):
    by_path = {n.get("path"): n for n in nodes if n.get("path")}
    for raw in warnings:
        if isinstance(raw, dict):
            fields = raw
        elif hasattr(raw, "details"):
            fields = raw.details
        else:
            path, _, _ = raw.rpartition(": ")
            fields = dict(code=_legacy(raw), path=path or None)
        code = fields.get("code", "unknown")
        category, impact, axes = DIAGNOSTICS.get(code, DIAGNOSTICS["unknown"])
        path = fields.get("path")
        n = by_path.get(path, {})
        region = fields.get("region") or n.get("visibleRect") or n.get("rect")
        if (
            n.get("hidden")
            or (region and min(region[2:]) <= 0)
            or (n.get("drawn") is False and impact not in ("blocking", "risk"))
        ):
            impact = "invisible"
        yield dict(
            code=code,
            path=path,
            component=fields.get("component") or n.get("graphic"),
            region=region,
            axes=fields.get("axes", axes),
            category=category,
            impact=impact,
        )


def confidence(nodes, warnings):
    counts = Counter()
    risks = Counter()
    codes = Counter()
    affected = {axis: set() for axis in AXES}
    for item in diagnostics(nodes, warnings):
        counts[item["category"]] += 1
        risks[item["impact"]] += 1
        codes[item["code"]] += 1
        if item["impact"] != "invisible":
            for axis in item["axes"]:
                if axis in affected:
                    affected[axis].add(item["code"])
    if nodes and nodes[0].get("pixelChecks") == "pending":
        affected["appearance"].add("geometry-only")
    dimensions = {
        axis: dict(comparable=not reasons, reasons=sorted(reasons))
        for axis, reasons in affected.items()
    }
    return dict(
        nodes=len(nodes),
        visibleGraphics=sum(
            bool(n.get("graphic")) and not n.get("hidden") for n in nodes
        ),
        warnings=dict(counts),
        codes=dict(codes),
        dimensions=dimensions,
        risk={
            r: risks[r]
            for r in ("blocking", "risk", "uncertain", "local", "invisible")
            if risks[r]
        },
        blocking=bool(risks["blocking"]),
        needsReview=bool(risks["blocking"] or risks["risk"]),
    )


def coverage(row, sample, options):
    """Keep execution state distinct from missing evidence and optional checks."""
    quality = row.get("quality", {})
    geometry_only = bool(row.get("geometryOnly"))
    dimensions = {
        axis: quality.get("dimensions", {}).get(axis, dict(comparable=True, reasons=[]))
        for axis in AXES
    }
    if geometry_only:
        dimensions["appearance"] = dict(comparable=False, reasons=["geometry-only"])
    scope = sample["scope"]
    nodes = sample["nodes"]
    statuses = Counter(n["state"] for n in nodes.values())
    expected = []
    for target in options.get("expectedNodes", []):
        rule = {"path": target} if isinstance(target, str) else target
        if any(
            rule.get(k, scope.get(k)) != scope.get(k)
            for k in ("case", "size", "state", "locale")
        ):
            continue
        pattern = rule["path"]
        matches = [n for n in nodes.values() if fnmatchcase(n["path"], pattern)]
        active = sum(n["state"] == "visible" for n in matches)
        expected.append(
            dict(
                path=pattern,
                matched=len(matches),
                visible=active,
                reason=None
                if active
                else ("hidden-or-ignored" if matches else "missing"),
            )
        )
    reasons = []
    if any(x["reason"] for x in expected):
        reasons.append("required-node-unavailable")
    if quality.get("blocking"):
        reasons.append("blocking-warning")
    if options.get("requireRelations") and not sample["comparisons"]:
        reasons.append("insufficient-relation-samples")
    for axis in options.get("requiredDimensions", []):
        if axis not in AXES:
            raise ValueError("Unknown comparison dimension " + str(axis))
        if not dimensions[axis]["comparable"]:
            reasons.append("incomparable-" + axis)
    execution = "rendered" if row.get("offlineRendered", True) else "reused"
    return dict(
        scope=scope,
        fingerprint=sample["fingerprint"],
        runId=row.get("runId"),
        result="unknown" if reasons else execution,
        execution=execution,
        pixels="pending" if geometry_only else "available",
        crops="unavailable" if geometry_only else "available",
        relations="comparable" if sample["comparisons"] else "insufficient samples",
        relationCandidates=sample["relationCandidates"],
        comparedNodes=len(sample["compared"]),
        nodes=dict(total=len(nodes), **statuses),
        expectedNodes=expected,
        dimensions=dimensions,
        warnings=quality.get("risk", {}),
        blocking=bool(reasons),
        reasons=reasons,
    )


def summarize_coverage(rows):
    outcomes = Counter(r["result"] for r in rows)
    counts = {
        field: outcomes[field]
        for field in ("rendered", "reused", "skipped", "unknown", "failed")
    }
    if sum(counts.values()) != len(rows):
        raise ValueError("Unknown coverage status")
    return dict(
        planned=len(rows),
        completed=len(rows) - counts["failed"] - counts["skipped"],
        execution=dict(Counter(r["execution"] for r in rows)),
        unknownReasons=dict(Counter(reason for r in rows for reason in r["reasons"])),
        **counts,
        cases=rows,
    )
