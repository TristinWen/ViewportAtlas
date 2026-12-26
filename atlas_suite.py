"""Render a shared manifest through offline previews, editor batches, or both."""

import argparse, json, shutil, tempfile, time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from collections import deque, Counter
from contextlib import nullcontext
from PIL import Image
from viewportatlas import size
from atlas_inputs import load_manifest
from uuid import uuid4
from atlas_quality import confidence, diagnostics
from atlas_memory import MemoryBudget
from atlas_io import counters, delta
from atlas_devices import device_for
from frame_cache import FrameCache, key, screen_data
from offline_ui import Preview, AssetIndex
from compare_ui import CLEAR, delta_stats, layout_stats


def read(path):
    return json.loads(path.read_text("utf-8-sig"))


def encode_frame(image, folder, compare, original=None):
    from atlas_png import encode

    encode(image, folder / "offline.png")
    if compare:
        return compare_frame(folder, image.height, image, original)


def compare_frame(folder, height, image=None, original=None):
    def source(name):
        if original and not (folder / name).exists():
            return original / name
        return folder / name

    with (
        (
            Image.open(source("offline.png")) if image is None else nullcontext(image)
        ) as off,
        Image.open(source("unity.png")) as live,
    ):
        from atlas_reference import canvas_mismatch, regions

        offline = read(source("offline.json"))
        receipt = read(source("unity.json"))
        problem = canvas_mismatch(offline, receipt, off.size)
        if problem:
            raise ValueError(f"Frames are not comparable in {folder.name}: {problem}")
        diff, metrics = delta_stats(
            live if live.mode == "RGB" else live.convert("RGB"), off.convert("RGB")
        )
        nodes = offline["nodes"]
        metrics["regions"] = regions(diff, nodes)
        diff.point(lambda v: min(255, v * 4)).save(folder / "diff.png")
    metrics.update(
        layout_stats(
            receipt,
            nodes,
            height,
        )
    )
    (folder / "metrics.json").write_text(json.dumps(metrics), encoding="utf8")
    return metrics


def agreement(rows):
    text = Counter()
    direct = linked = total = within = 0
    similarity = ssim = 0
    worst = None
    edge_samples = []
    for row in rows:
        stats = read(Path(row["folder"]) / "metrics.json")
        text.update(stats["tmp"])
        edge_samples.extend(stats["edgeErrors"].values())
        if worst is None or stats["ssim8"] < worst["ssim8"]:
            worst = dict(
                case=row["case"],
                size=[row["width"], row["height"]],
                ssim8=stats["ssim8"],
            )
        direct += stats["directMatched"]
        linked += len(stats["submeshOwners"])
        total += stats["total"]
        within += sum(e <= 1 for e in stats["edgeErrors"].values())
        similarity += stats["within10"]
        ssim += stats["ssim8"]
    return dict(
        worstFrame=worst,
        p95Edge=sorted(edge_samples)[(len(edge_samples) * 95 - 1) // 100]
        if edge_samples
        else None,
        meanSSIM8=round(ssim / len(rows), 5),
        meanWithin10=round(similarity / len(rows), 3),
        direct=direct,
        submeshes=linked,
        total=total,
        edgesWithin1=within,
        tmp=dict(text),
    )


def execute(
    root,
    manifest,
    output,
    backend="both",
    chunk=12,
    force=False,
    *,
    trusted=None,
    geometry=False,
    trace=False,
    workers=2,
    locked=False,
):
    from atlas_transaction import transaction

    if geometry and backend != "offline":
        raise ValueError("Geometry mode is offline only")
    if not 1 <= workers <= 4:
        raise ValueError("workers must be 1..4")
    with (
        transaction(root, output, locked) as tx,
        ThreadPoolExecutor(max_workers=workers) as pool,
    ):
        tx.geometry = geometry
        tx.trace = trace
        tx.workers = workers
        return _run(root, manifest, output, backend, chunk, force, pool, tx, trusted)


def _run(root, manifest, output, backend, chunk, force, pool, tx, trusted):
    start = time.monotonic()
    io_start = counters()
    pending = deque()
    compared = {}
    timings = Counter()
    memory = MemoryBudget(tx.workers)

    def encode_timed(*args):
        tick = time.perf_counter()
        result = encode_frame(*args)
        return result, time.perf_counter() - tick

    def commit():
        future, directory, signature, inputs, _ = pending.popleft()
        metrics, seconds = future.result()
        timings["encodeAndInlineCompare"] += seconds
        if metrics is not None:
            compared[directory] = metrics
        cache.store(
            tx.changed[directory], "offline", signature, inputs, owner=directory
        )

    if not 1 <= chunk <= 128:
        raise ValueError("batch size must be 1..128")
    root = root.resolve()
    from atlas_guard import budget

    output = tx.output
    if any(output.is_relative_to(root / d) for d in ("Assets", "Packages")):
        raise ValueError("Use an output folder outside project assets")
    config = load_manifest(manifest, root)
    font_policy = config.get("fontPolicy", "project")
    if font_policy not in ("project", "pillow"):
        raise ValueError("Expected project or pillow fontPolicy")
    run_id = uuid4().hex[:12]
    manifest_key = key(config)
    reference = size(config.get("reference", "1125x2436"))
    sizes = list(dict.fromkeys(map(size, config["sizes"])))
    if not sizes or not config["cases"]:
        raise ValueError("Empty suite")
    budget(len(config["cases"]), sizes)
    native = []
    rows = []
    index = AssetIndex(root)
    index.start_index()
    from atlas_records import Records

    cache = FrameCache(index, force)
    cache.records = Records(output, "frames", len(config["cases"]) * len(sizes))
    cache.geometry = tx.geometry
    signatures = {}
    deps = {}
    drawn = 0
    failures = []
    used = set()
    timings["setupAndDiscovery"] = time.monotonic() - start
    for case in config["cases"]:
        name = case["id"]
        if (
            not name.replace("-", "").replace("_", "").isalnum()
            or name.casefold() in used
        ):
            raise ValueError("Invalid or duplicate case id")
        used.add(name.casefold())
        host = case["host"]
        prefab = (root / host).resolve()
        if (
            not any(prefab.is_relative_to(root / d) for d in ("Assets", "Packages"))
            or prefab.suffix != ".prefab"
        ):
            raise ValueError("Invalid prefab")
        data = case.get("data", {})
        if isinstance(data, str):
            data = read(manifest.parent / data)
        fill = case.get("fillRoot", True)
        preview = None
        index.dependencies = {prefab}
        for attr in ("styles", "materials", "atlases"):
            getattr(index, attr).clear()
        for common in (
            "ProjectSettings/ProjectSettings.asset",
            "ProjectSettings/ProjectVersion.txt",
            "Packages/manifest.json",
            "Packages/packages-lock.json",
        ):
            index.dependencies.add(root / common)
        index.dependencies.update(p / "package.json" for p in cache.packages.values())
        for dep in case.get("dependencies", []):
            path = (root / dep).resolve()
            if not path.is_relative_to(root) or not path.is_file():
                raise ValueError("Invalid explicit dependency")
            index.dependencies.add(path)
        for w, h in sizes:
            folder = output / name / f"{w}x{h}"
            if not folder.resolve().is_relative_to(output):
                raise ValueError("Invalid output")

            device = device_for(config, w, h)
            row = dict(
                case=name,
                width=w,
                height=h,
                folder=str(folder),
                geometryOnly=tx.geometry,
                trace=tx.trace,
                device=device,
            )
            rows.append(row)
            signature = key(
                [
                    cache.version,
                    host,
                    w,
                    h,
                    reference,
                    fill,
                    screen_data(data, w, h, device),
                    device,
                    tx.geometry,
                    tx.trace,
                    font_policy,
                    case.get("dependencies", []),
                ]
            )
            row.update(
                runId=run_id,
                projectId=cache.project,
                backend=backend,
                manifestKey=manifest_key,
                inputKey=signature,
                host=host,
                state=case.get("state"),
                locale=case.get("locale"),
                scenario=case.get("scenario"),
                conditions=dict(
                    platform=cache.environment,
                    fontPolicy=font_policy,
                    reference=reference,
                    fillRoot=fill,
                    device=device,
                ),
            )
            if backend != "offline":
                from composition_plan import capabilities, snapshot

                row["context"] = "isolated-editor"
                row["plan"] = snapshot(data, w, h, device)["digest"]
                row["capabilities"] = capabilities(
                    data, strict=bool(config.get("strictComparison"))
                )
            row["portableKey"] = key(
                [host, w, h, reference, fill, screen_data(data, w, h, device), device]
            )
            signatures[folder] = signature
            need_off = backend != "unity" and not cache.hit(
                folder, "offline", signature
            )
            need_live = backend != "offline" and not cache.hit(
                folder, "unity", signature
            )
            if need_off and tx.recover(cache, folder, "offline", signature):
                need_off = False
            if need_live and tx.recover(cache, folder, "unity", signature):
                need_live = False
            row.update(offlineRendered=need_off, unityCaptured=need_live)
            if need_off and not tx.geometry:
                # Reserve for the largest in-flight buffer before allocating a
                # mixed-size frame. Pending jobs may include inline comparisons.
                largest = max([w * h, *(job[-1] for job in pending)])
                limit = memory.limit(largest, compare=backend == "both")
                while len(pending) >= limit:
                    commit()
            try:
                tick = time.perf_counter()
                if need_off and preview is None:
                    preview = Preview(
                        root,
                        prefab,
                        font="pillow:default" if font_policy == "pillow" else None,
                        index=index,
                    )
                    preview.configure(data)
                    timings["parseAndBind"] += time.perf_counter() - tick
                if need_off:
                    ref = reference[::-1] if w >= h else reference
                    tick = time.perf_counter()
                    im, warnings, nodes = preview.draw(
                        w,
                        h,
                        fill,
                        ref,
                        int(h / ref[1] < w / ref[0]),
                        background=CLEAR,
                        device=device,
                        geometry_only=tx.geometry,
                        trace=tx.trace,
                    )
                    span = time.perf_counter() - tick
                    blend = getattr(preview, "blend_seconds", 0)
                    timings["layoutAndDraw"] += span
                    timings["blend"] += blend
                    timings["layoutAndLayers"] += max(0, span - blend)
            except Exception as exc:
                if backend != "offline" or isinstance(exc, MemoryError):
                    raise
                rows.pop()
                preview = None
                failures.append(dict(case=name, size=f"{w}x{h}", error=str(exc)[:400]))
                continue
            if need_off:
                if case.get("scenario"):
                    warnings.extend(case["scenario"].get("warnings", []))
                drawn += 1
                row["quality"] = cache.quality[folder] = confidence(nodes, warnings)
                stage = tx.stage(folder)
                (stage / "offline.json").write_text(
                    json.dumps(
                        dict(
                            warnings=warnings,
                            nodes=nodes,
                            canvas=dict(
                                reference=nodes[0]
                                .get("scaleInfo", {})
                                .get("reference"),
                                fillRoot=fill,
                                scale=nodes[0]["canvasScale"],
                            )
                            if nodes and "canvasScale" in nodes[0]
                            else None,
                            diagnostics=list(diagnostics(nodes, warnings)),
                        )
                    ),
                    encoding="utf8",
                )
                if tx.geometry:
                    cache.store(
                        stage,
                        "offline",
                        signature,
                        index.dependencies.copy(),
                        owner=folder,
                    )
                    continue
                if hasattr(trusted, "remember"):
                    trusted.remember((name, folder.name), im, nodes)
                inline = backend == "both" and not need_live and w * h <= 8000000
                future = pool.submit(encode_timed, im, stage, inline, folder)
                pending.append(
                    (future, folder, signature, index.dependencies.copy(), w * h)
                )
                del im
            elif backend != "unity":
                row["quality"] = cache.quality[folder]
            if need_live:
                deps[folder] = {
                    prefab,
                    *(
                        p
                        for p in index.dependencies
                        if p.is_relative_to(root / "ProjectSettings")
                        or p.is_relative_to(root / "Packages")
                    ),
                    *((root / d).resolve() for d in case.get("dependencies", [])),
                }
                native.append(((host, data, w, h, reference, fill, device), folder))
    while pending:
        commit()
    index.flush_index()
    from project_rules import save

    save(output / "failures.json", failures)
    if failures:
        # A first run can expose successful frames for diagnosis. Never replace
        # any previously published frame with a failed run.
        if not (output / "suite.json").exists():
            tx.publish(rows, partial=True)
        save(output / "partial.json", rows)
        save(
            output / "failed-coverage.json",
            dict(
                planned=len(rows) + len(failures),
                completed=len(rows),
                failed=len(failures),
                runId=run_id,
            ),
        )
        raise ValueError(
            f"{len(failures)} failed, {len(rows)} completed. "
            f"Baseline unchanged. See {output / 'failures.json'}. First: {failures[0]}"
        )
    batches = 0
    editor_runs = []
    pixel_limit = 32_000_000

    def capture(group):
        nonlocal batches, pixel_limit
        from native_batch import capture_batch, EditorUnavailable
        from subprocess import TimeoutExpired

        with tempfile.TemporaryDirectory() as tmp:
            batches += 1
            started = time.perf_counter()
            try:
                pairs = list(
                    capture_batch(root, [item[0] for item in group], Path(tmp))
                )
                if len(pairs) != len(group):
                    raise ValueError("Incomplete native batch")
            except (EditorUnavailable, FileNotFoundError, TimeoutExpired) as exc:
                save(
                    output / "failures.json",
                    [
                        dict(
                            case=folder.parent.name,
                            size=folder.name,
                            error=str(exc)[:400],
                            backend="unity",
                        )
                        for frame, folder in group
                    ],
                )
                raise
            except (RuntimeError, ValueError, OSError) as exc:
                if len(group) > 1:
                    mid = len(group) // 2
                    capture(group[:mid])
                    capture(group[mid:])
                else:
                    folder = group[0][1]
                    failures.append(
                        dict(
                            case=folder.parent.name,
                            size=folder.name,
                            backend="unity",
                            error=str(exc)[:400],
                        )
                    )
                return
            elapsed = max(0.001, time.perf_counter() - started)
            area = sum(frame[2] * frame[3] for frame, _ in group)
            editor_runs.append(
                dict(frames=len(group), pixels=area, seconds=round(elapsed, 4))
            )
            timings["editor"] += elapsed
            # Keep subsequent batches comfortably within the transport deadline.
            if elapsed >= 12:
                pixel_limit = max(1_000_000, min(32_000_000, int(area * 20 / elapsed)))
            for (frame, folder), (png, boxes) in zip(group, pairs, strict=True):
                try:
                    with Image.open(png) as im:
                        if im.size != tuple(frame[2:4]) or all(
                            a == b for a, b in im.convert("RGB").getextrema()
                        ):
                            raise ValueError("Invalid native image")
                    if not isinstance(read(boxes).get("boxes"), list):
                        raise ValueError("Missing native bounds")
                    stage = tx.stage(folder)
                    shutil.copyfile(png, stage / "unity.png")
                    shutil.copyfile(boxes, stage / "unity.json")
                    cache.store(
                        stage,
                        "unity",
                        signatures[folder],
                        deps[folder],
                        boxes.with_suffix(".deps"),
                    )
                except (ValueError, OSError, AttributeError) as exc:
                    failures.append(
                        dict(
                            case=folder.parent.name,
                            size=folder.name,
                            backend="unity",
                            error=str(exc)[:400],
                        )
                    )

    group = []
    pixels = 0
    for item in native:
        cost = item[0][2] * item[0][3]
        if group and (len(group) >= chunk or pixels + cost > pixel_limit):
            capture(group)
            group = []
            pixels = 0
        group.append(item)
        pixels += cost
    if group:
        capture(group)
    if failures:
        save(output / "failures.json", failures)
        save(
            output / "failed-coverage.json",
            dict(
                planned=len(rows),
                failed=len(failures),
                completed=len(rows) - len(failures),
                runId=run_id,
            ),
        )
        raise ValueError(f"{len(failures)} editor frames failed. See failures.json")
    if backend == "both":
        comparisons = deque()

        def finish_comparison():
            row, folder, signature, future = comparisons.popleft()
            metrics = future.result()
            cache.store(tx.changed[folder], "compare", signature)
            row.update({k: metrics[k] for k in ("mae", "matched", "total", "maxEdge")})

        for row in rows:
            folder = Path(row["folder"])
            diff_key = key(
                [
                    signatures[folder],
                    *[
                        cache.digest(tx.source(folder, p.name))
                        for kind in ("offline", "unity")
                        for p in cache.files(folder, kind)
                    ],
                ]
            )
            if folder in compared:
                metrics = compared.pop(folder)
                cache.store(tx.changed[folder], "compare", diff_key)
                row.update(
                    {k: metrics[k] for k in ("mae", "matched", "total", "maxEdge")}
                )
                continue
            if cache.hit(folder, "compare", diff_key):
                metrics = read(folder / "metrics.json")
                row.update(
                    {k: metrics[k] for k in ("mae", "matched", "total", "maxEdge")}
                )
                continue
            pixels = row["width"] * row["height"]
            largest = max(
                [pixels, *(job[0]["width"] * job[0]["height"] for job in comparisons)]
            )
            limit = min(2, memory.limit(largest, compare=True))
            if pixels > 8000000 or limit == 1:
                while comparisons:
                    finish_comparison()
                metrics = compare_frame(
                    tx.stage(folder), row["height"], original=folder
                )
                cache.store(tx.changed[folder], "compare", diff_key)
                row.update(
                    {k: metrics[k] for k in ("mae", "matched", "total", "maxEdge")}
                )
            else:
                while len(comparisons) >= limit:
                    finish_comparison()
                comparisons.append(
                    (
                        row,
                        folder,
                        diff_key,
                        pool.submit(
                            compare_frame, tx.stage(folder), row["height"], None, folder
                        ),
                    )
                )
        while comparisons:
            finish_comparison()
    if trusted is not None:
        trusted.update(cache.proofs)
    before_publish = time.perf_counter()
    tx.publish(rows)
    tx.retire(rows)
    timings["publish"] = time.perf_counter() - before_publish
    for (case_name, frame_size, kind), stamp in cache.staged.items():
        cache.records.remember(
            output / case_name / frame_size / (kind + ".stamp"), stamp
        )
    cache.records.flush()
    save(
        output / "dependencies.json",
        {k: sorted(v) for k, v in cache.dependents.items()},
    )
    save(
        output / "performance.json",
        dict(
            resumed=tx.resumed,
            editorBatches=editor_runs,
            processIO=delta(io_start),
            renderCache=index.render_cache_stats()
            if hasattr(index, "render_cache_stats")
            else {},
            stageSeconds={k: round(v, 6) for k, v in timings.items()},
            memory=memory.report(),
            hashSeconds=round(cache.hash_seconds, 5),
            hashBytes=cache.bytes_read,
            metadataHits=cache.records.hits,
            hashFiles=len(cache.hashes),
            misses=cache.reasons,
            firstMiss=cache.first_miss,
            engines=cache.engines,
        ),
    )
    from output_retention import retain

    kinds = {
        "offline": ["offline"],
        "unity": ["unity"],
        "both": ["offline", "unity", "diff"],
    }[backend]
    for kind in [] if tx.geometry else kinds:
        retain(
            output,
            "suite-" + kind,
            (Path(row["folder"]) / (kind + ".png") for row in rows),
        )
    report = output / "suite.json"

    return dict(
        frames=len(rows),
        offlineRendered=drawn,
        reviewFrames=sum(
            row.get("quality", {}).get("needsReview", False) for row in rows
        ),
        unityCaptured=len(native),
        resumed=tx.resumed,
        cacheHits=cache.hits,
        editorBatches=batches,
        seconds=round(time.monotonic() - start, 2),
        report=str(report),
        **(dict(agreement=agreement(rows)) if backend == "both" else {}),
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--backend", choices=["offline", "unity", "both"], default="offline")
    p.add_argument("--chunk", type=int, default=12)
    p.add_argument("--force", action="store_true")
    args = p.parse_args()
    try:
        print(json.dumps(execute(**vars(args))))
    except Exception as e:
        p.exit(1, json.dumps(dict(error=str(e)[:900])) + "\n")
