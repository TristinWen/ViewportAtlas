"""Run disposable offline cold, cached, forced and single-frame change probes."""

from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from unittest.mock import patch
from time import perf_counter
from atlas_memory import RssSampler, process_bytes
import os, shutil, json, math


def measure(root, manifest, checks, repeat=1, extended=False):
    from atlas_checks import review
    from atlas_suite import execute, read
    from atlas_inputs import load_manifest
    from project_rules import ProjectRules, save, digest

    if not 1 <= repeat <= 30:
        raise ValueError("Expected repeat 1..30")
    home = ProjectRules(root).home
    samples = {}

    def one(name, path, force=False, fixture=None):
        project, output, options = (root, out, checks) if fixture is None else fixture
        from atlas_checks import ReviewFrames

        trusted = ReviewFrames()
        with RssSampler() as sampler:
            t = perf_counter()
            render = execute(
                project, path, output, "offline", force=force, trusted=trusted
            )
            painted = perf_counter()
            sampler.sample()
            result = review(output, options, True, force=force, trusted=trusted)
            checked = perf_counter()
        rows = read(output / "suite.json")
        files = [
            Path(row["folder"]) / f"offline.{suffix}"
            for row in rows
            for suffix in ("png", "json")
        ]
        hashes = list(
            map(digest, [*files, output / "issues.json", output / "groups.json"])
        )
        perf = read(output / "performance.json")
        info = dict(
            seconds=round(checked - t, 5),
            render=round(painted - t, 5),
            workload="project" if fixture is None else "orbit-shared-texture",
            sampledPeakRssBytes=sampler.peak,
            peakProcessBytes=process_bytes()[1],
            minimumWorkers=perf["memory"]["minimumLimit"],
            checks=round(checked - painted, 5),
            rendered=render["offlineRendered"],
            checked=result["checked"],
            issues=result["issues"],
            frames=len(rows),
            stages=perf["stageSeconds"],
            processIO=perf.get("processIO"),
            hashBytes=perf["hashBytes"],
            hashSeconds=perf["hashSeconds"],
            evidenceBytes=sum(p.stat().st_size for p in files),
            summaryBytes=len(json.dumps(result).encode()),
        )
        samples.setdefault(name, []).append(info)
        return hashes

    for _ in range(repeat):
        with (
            TemporaryDirectory() as t,
            patch.dict(os.environ, VIEWPORTATLAS_HOME=str(Path(t) / "cache")),
        ):
            out = Path(t) / "out"
            new = ProjectRules(root).home
            new.mkdir(parents=True, exist_ok=True)
            # Preserve approved inputs but never seed the GUID or frame caches.
            if home.exists():
                for src in home.rglob("*.json"):
                    if src.name in {
                        "assets.json",
                        "guid-index.json",
                        "index.json",
                    } or not src.resolve().is_relative_to(home):
                        continue
                    dest = new / src.relative_to(home)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dest)
            original = one("cold", manifest)
            if one("warm", manifest) != original:
                raise ValueError("Cached results differ")
            if extended:
                if one("force", manifest, True) != original:
                    raise ValueError("Forced results differ")
                data = load_manifest(manifest, root)
                case = data["cases"][0]
                w, h = map(int, data["sizes"][0].split("x"))
                node = read(out / case["id"] / data["sizes"][0] / "offline.json")[
                    "nodes"
                ][0]
                case.setdefault("data", {}).setdefault("overrides", []).append(
                    dict(
                        path=node["path"],
                        when=dict(width=w, height=h),
                        scale=[0.97, 0.97, 1],
                    )
                )
                for c in data["cases"]:
                    c.pop("pseudo", None)
                    c.pop("keyframe", None)
                trial = Path(t) / "trial.json"
                save(trial, data)
                if one("edited", trial) != one("editedForce", trial, True):
                    raise ValueError("Incremental changes differ from force")
                if one("restore", manifest) != original:
                    raise ValueError("Restored results differ")
                # Exercise a real shared texture invalidation without changing
                # project assets or cloning a potentially very large checkout.
                from PIL import Image

                example = Path(__file__).resolve().parent / "examples/orbit"
                shared = Path(t) / "shared"
                shutil.copytree(example / "Assets", shared / "Assets")
                probe = (shared, Path(t) / "texture-output", {})
                spec = shared / "suite.json"
                shutil.copyfile(example / "suite.json", spec)
                before = one("sharedSeed", spec, fixture=probe)
                image = Image.new("RGB", (1600, 900), (16, 33, 80))
                image.save(shared / "Assets/Aster.png")
                image.close()
                altered = one("sharedImage", spec, fixture=probe)
                if before == altered or samples["sharedImage"][-1]["rendered"] < 2:
                    raise ValueError(
                        "Shared image did not invalidate both fixture frames"
                    )
                if altered != one("sharedForce", spec, force=True, fixture=probe):
                    raise ValueError("Shared image results differ from force")
    warm = samples["warm"][-1]
    stages = {}
    for name, runs in samples.items():
        times = sorted(x["seconds"] for x in runs)
        phase = {}
        for key in set().union(*(x["stages"] for x in runs)):
            values = sorted(x["stages"].get(key, 0) for x in runs)
            phase[key] = dict(
                p50=median(values), p95=values[math.ceil(len(values) * 0.95) - 1]
            )
        stages[name] = dict(
            phaseSeconds=phase,
            p50=median(times),
            sampledPeakRssBytes=max(
                (
                    x["sampledPeakRssBytes"]
                    for x in runs
                    if x["sampledPeakRssBytes"] is not None
                ),
                default=None,
            ),
            p95=times[math.ceil(len(times) * 0.95) - 1],
            last=runs[-1],
        )
    return dict(
        frames=warm["frames"],
        coldSeconds=stages["cold"]["p50"],
        cachedSeconds=stages["warm"]["p50"],
        rerendered=warm["rendered"],
        rechecked=warm["checked"],
        identical=True,
        issues=warm["issues"],
        evidenceBytes=warm["evidenceBytes"],
        summaryBytes=warm["summaryBytes"],
        repeat=repeat,
        peakProcessBytes=process_bytes()[1],
        rssSampleIntervalMs=round(RssSampler.interval * 1000),
        stages=stages,
    )
