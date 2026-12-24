"""Measure cold and cached offline passes in a disposable output directory."""

import json
import tempfile
import time
from pathlib import Path
from hashlib import sha256


def measure(root, manifest, checks):
    from atlas_checks import review
    from atlas_suite import execute, read

    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder)
        timings = []
        reference = None
        for _ in range(2):
            start = time.perf_counter()
            render = execute(root, manifest, out, "offline")
            result = review(out, checks, True)
            timings.append(round(time.perf_counter() - start, 4))
            rows = read(out / "suite.json")
            paths = [
                Path(row["folder"]) / name
                for row in rows
                for name in ("offline.png", "offline.json")
            ]
            digest = [
                sha256(p.read_bytes()).digest() for p in paths + [out / "issues.json"]
            ]
            if reference is not None and digest != reference:
                raise ValueError("Cached results differ")
            reference = digest
        return dict(
            frames=len(rows),
            coldSeconds=timings[0],
            cachedSeconds=timings[1],
            rerendered=render["offlineRendered"],
            rechecked=result["checked"],
            identical=True,
            issues=result["issues"],
            evidenceBytes=sum(p.stat().st_size for p in paths),
            summaryBytes=len(json.dumps(result).encode()),
        )
