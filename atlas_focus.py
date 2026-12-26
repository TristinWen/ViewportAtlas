"""Bounded local queries and evidence selection. Never fetch tokenizers."""

import json

from frame_cache import key


def read(p, default=None):
    return json.loads(p.read_bytes()) if p.is_file() else default


def encode(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def limit_rows(data, field, start, limit, budget=None):
    if not 1 <= limit <= 500 or start < 0:
        raise ValueError("Expected limit 1..500 and offset >=0")
    if budget is not None and not 96 <= budget <= 100000:
        raise ValueError("Expected budget 96..100000")
    rows = data[field]
    data[field] = rows[start : start + limit]
    while True:
        end = start + len(data[field])
        data["remaining"] = max(0, len(rows) - end)
        if data["remaining"]:
            data["next"] = end
        else:
            data.pop("next", None)
        if not budget or len(encode(data).encode()) <= budget:
            break
        if not data[field]:
            data["budgetExceeded"] = True
            break
        data[field].pop()
        if not data[field]:
            data["requiresLargerBudget"] = True
    return data


def inspect_nodes(output, a, state, root=None):
    frame = output / a.case / a.size / "offline.json"
    items = read(frame)["nodes"]
    field = getattr(a, "fields", None)
    fields = field.split(",") if field else None
    uid = getattr(a, "node_id", None)
    relation = getattr(a, "relation", "self")

    def identity(n):
        return str(
            n.get("stableId")
            or n.get("nodeId")
            or key([a.case, n.get("fileID"), n.get("instanceKey"), n["path"]])[:12]
        )

    selected = [
        n
        for n in items
        if a.match.casefold() in n["path"].casefold()
        and (uid is None or uid in (identity(n), str(n.get("fileID"))))
    ]
    if relation != "self":
        if len(selected) != 1:
            raise ValueError("Select one node for relation queries")
        path = selected[0]["path"]

        def include(n):
            part = n["path"]
            if relation == "parent":
                return part == path.rpartition("/")[0]
            if relation == "siblings":
                return (
                    part != path and part.rpartition("/")[0] == path.rpartition("/")[0]
                )
            if relation == "ancestors":
                return path.startswith(part + "/")
            return part.startswith(path + "/")

        selected = [n for n in items if include(n)]
    locate = None
    if fields and "sourceChain" in fields and root and not state.get("stale"):
        from atlas_locations import locator

        locate = locator(
            root, read(output / "dependencies.json", {}), f"{a.case}/{a.size}"
        )
    nodes = []
    for n in selected:
        if fields and "sourceChain" in fields:
            n["sourceChain"] = locate(n.get("sourceId", "")) if locate else []
        n["nodeId"] = identity(n)
        nodes.append({k: n[k] for k in fields if k in n} if fields else n)
    return limit_rows(
        dict(**state, count=len(nodes), nodes=nodes, report=str(frame)),
        "nodes",
        getattr(a, "offset", 0),
        a.limit,
        getattr(a, "budget", None),
    )


def group_id(row):
    if row.get("groupId"):
        return row["groupId"]
    return key(
        [
            row.get(k)
            for k in (
                "case",
                "kind",
                "fileID",
                "path",
                "otherID",
                "relation",
                "assertion",
            )
        ]
    )[:10]


def focus(out, a, stats=None):
    session = read(out / "review-run.json", {})
    summary = stats if stats is not None else session.get("stats", {})
    frames = read(out / "suite.json", [])
    if not frames or frames[0].get("runId") != session.get("runId"):
        raise ValueError("Unverified output. Run verify first")
    delta = read(out / "changes.json", {})
    rows = read(out / "groups.json", [])
    sources = {r["case"]: r.get("host") for r in frames}
    changes = {
        group_id(r): name for name in ("changed", "added") for r in delta.get(name, [])
    }
    counts = (
        "frames",
        "rendered",
        "checked",
        "unknown",
        "untested",
        "unverified",
        "rebaseline",
        "newScopes",
        "added",
        "resolved",
        "changed",
        "ignored",
        "deleted",
        "hidden",
        "appearance",
        "observations",
        "issues",
        "groups",
        "newHigh",
    )
    data = dict(
        schemaVersion=2,
        run=session["runId"],
        baseline=summary.get("baseline"),
        counts={
            k: summary[k]
            for k in counts
            if summary.get(k)
            or k in ("frames", "unknown", "untested", "added", "resolved", "changed")
        },
    )
    if summary.get("geometryOnly"):
        data.update(pixelChecks="pending")
    failures = read(out / "failures.json", [])
    if failures:
        data.update(failed=len(failures), failure=failures[0], lastSuccessful=True)
    level = getattr(a, "detail", "focus")
    if level == "summary":
        return data
    ranked = sorted(
        rows,
        key=lambda r: (
            r["priority"] != "high",
            group_id(r) not in changes,
            r["priority"] == "review",
            -len(r["sizes"]),
        ),
    )
    choices = []
    for r in ranked:
        i = group_id(r)
        if getattr(a, "id", None) and a.id not in (i, r.get("groupId")):
            continue
        if (
            getattr(a, "delta", False)
            and i not in changes
            and not summary.get("baseline")
        ):
            continue
        if getattr(a, "priority", None) and r["priority"] != a.priority:
            continue
        item = dict(id=i, change=changes.get(i, "existing"), source=sources[r["case"]])
        if level == "full":
            item.update(r)
        else:
            item.update(
                {
                    k: r[k]
                    for k in (
                        "case",
                        "path",
                        "fileID",
                        "kind",
                        "priority",
                        "example",
                        "other",
                        "expected",
                        "actual",
                        "firstAffectedAncestor",
                        "affectedDescendants",
                        "riskReason",
                    )
                    if k in r
                }
            )
            item.update(size=r["sizes"][0], affected=len(r["sizes"]))
        choices.append(item)
    data["items"] = choices
    if getattr(a, "evidence", False):
        count = getattr(a, "max_images", 3)
        pixels = getattr(a, "max_pixels", 12_000_000)
        if not 0 <= count <= 24 or pixels < 0:
            raise ValueError("Expected 0..24 images and a nonnegative pixel budget")
        selected = {i["id"] for i in choices}
        data.update(
            select_frames(
                ranked, selected, 0 if summary.get("geometryOnly") else count, pixels
            )
        )
        # Drop optional image references before removing the last actionable row.
        if a.budget and choices:
            while (
                data["evidence"]
                and len(
                    encode(
                        dict(
                            data,
                            items=choices[a.offset : a.offset + 1],
                            remaining=len(choices),
                            next=len(choices),
                        )
                    ).encode()
                )
                > a.budget
            ):
                removed = data["evidence"].pop()
                data["pixels"] -= area(removed["path"].split("/")[-2])
                data["unrepresented"] += removed["groups"]
    if getattr(a, "dictionary", False):
        return packed_page(data, a)
    return limit_rows(data, "items", a.offset, a.limit, a.budget)


def packed_page(data, a):
    """Use explicit, lossless references only when they shrink the response."""
    from collections import Counter

    def packed(page):
        items = page["items"]
        occurrences = Counter(
            v
            for row in items
            for v in row.values()
            if isinstance(v, str) and len(v) > 12
        )
        dictionary = {
            v: i
            for i, (v, n) in enumerate(
                (item for item in occurrences.items() if item[1] >= 2)
            )
        }
        if not dictionary:
            return page
        encoded = [
            {
                k: {"$ref": dictionary[v]}
                if isinstance(v, str) and v in dictionary
                else v
                for k, v in row.items()
            }
            for row in items
        ]
        candidate = dict(page, dictionary=list(dictionary), items=encoded)
        return (
            candidate
            if len(encode(candidate).encode()) < len(encode(page).encode())
            else page
        )

    if a.budget is not None and not 96 <= a.budget <= 100000:
        raise ValueError("Expected budget 96..100000")
    page = packed(limit_rows(dict(data), "items", a.offset, a.limit))
    if not a.budget or len(encode(page).encode()) <= a.budget:
        return page
    low, high = 1, len(page["items"]) - 1
    best = None
    while low <= high:
        count = (low + high) // 2
        candidate = packed(limit_rows(dict(data), "items", a.offset, count))
        if len(encode(candidate).encode()) <= a.budget:
            best = candidate
            low = count + 1
        else:
            high = count - 1
    return best or limit_rows(data, "items", a.offset, a.limit, a.budget)


def select_frames(ranked, selected, count, budget):
    """Greedy cover, maximizing new high-priority groups, then total useful groups per shot."""
    by_frame = {}
    high = set()
    for row in ranked:
        uid = group_id(row)
        if uid not in selected:
            continue
        if row["priority"] == "high":
            high.add(uid)
        for size in row["sizes"]:
            by_frame.setdefault((row["case"], size), set()).add(uid)
    missing = set(selected)
    images = []
    pixels = 0
    while missing and len(images) < count:

        def candidates():
            for frame, ids in by_frame.items():
                weight = area(frame[1])
                if pixels + weight <= budget and (new := ids & missing):
                    yield len(new & high), len(new), -weight, frame

        best = max(candidates(), default=None)
        if not best:
            break
        _, covered, cost, frame = best
        images.append(dict(path="/".join([*frame, "offline.png"]), groups=covered))
        pixels -= cost
        missing -= by_frame[frame]
    return dict(evidence=images, unrepresented=len(missing), pixels=pixels)


def area(label):
    w, h = map(int, label.split("x"))
    return w * h


def costs(out, events=None):
    # Exact BPE only when the optional tokenizer's data is already cached.
    import os, hashlib, tempfile
    from pathlib import Path

    engine = None
    name = "o200k_base"
    url = "https://openaipublic.blob.core.windows.net/encodings/" + name + ".tiktoken"
    home = os.getenv(
        "TIKTOKEN_CACHE_DIR",
        os.getenv(
            "DATA_GYM_CACHE_DIR", str(Path(tempfile.gettempdir()) / "data-gym-cache")
        ),
    )
    cache = Path(home) / hashlib.sha1(url.encode()).hexdigest()
    if home and cache.is_file():
        try:
            import tiktoken

            if (
                hashlib.sha256(cache.read_bytes()).hexdigest()
                == "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d"
            ):
                engine = tiktoken.get_encoding(name)
        except (ImportError, ValueError, KeyError, OSError, TypeError):
            pass
    result = {}
    for label, paths in [
        (
            "nodes",
            [
                out / r["case"] / f"{r['width']}x{r['height']}" / "offline.json"
                for r in read(out / "suite.json", [])
            ],
        )
    ] + [
        (n, [out / (n + ".json")])
        for n in ("issues", "groups", "changes", "review-run")
    ]:
        size = tokens = 0
        for path in paths:
            if not path.resolve().is_relative_to(out.resolve()):
                raise ValueError("Invalid report path")
            if not path.is_file():
                continue
            raw = path.read_bytes()
            size += len(raw)
            if engine:
                tokens += len(engine.encode_ordinary(raw.decode()))
        result[label] = dict(bytes=size, tokens=tokens if engine else None)
    session = None
    if events:
        counts = {}
        images = []
        turns = 0
        image_tokens = unknown_images = 0
        with events.open(encoding="utf-8-sig") as stream:
            for line in stream:
                event = json.loads(line)
                kind = event["kind"]
                if kind == "image":
                    dimensions = [event["width"], event["height"]]
                    if not all(type(v) is int and v > 0 for v in dimensions):
                        raise ValueError("Invalid image size")
                    images.append(dimensions)
                    cost = event.get("tokens")
                    if cost is None:
                        unknown_images += 1
                    elif type(cost) is int and cost >= 0:
                        image_tokens += cost
                    else:
                        raise ValueError("Invalid image token count")
                    continue
                if kind not in (
                    "prompt",
                    "skill",
                    "toolInput",
                    "toolOutput",
                    "response",
                ):
                    raise ValueError("Unknown session event")
                turns += int(kind == "toolInput")
                raw = event.get("text", "")
                count = event.get("tokens")
                if count is None and raw and engine:
                    count = len(engine.encode_ordinary(raw))
                bucket = counts.setdefault(kind, dict(bytes=0, tokens=0, unknown=0))
                bucket["events"] = bucket.get("events", 0) + 1
                bucket["bytes"] += len(raw.encode())
                if count is None:
                    bucket["unknown"] += 1
                elif type(count) is int and count >= 0:
                    bucket["tokens"] += count
                else:
                    raise ValueError("Invalid event token count")
        session = dict(
            text=counts,
            images=images,
            calls=turns,
            knownTextTokens=sum(v["tokens"] for v in counts.values()),
            imageCount=len(images),
            imagePixels=sum(w * h for w, h in images),
            unknownImages=unknown_images,
            knownImageTokens=image_tokens,
            unknownTextEvents=sum(v["unknown"] for v in counts.values()),
            turns=counts.get("prompt", {}).get("events", 0),
        )
        session["totalTokens"] = (
            None
            if session["unknownImages"] or session["unknownTextEvents"]
            else session["knownTextTokens"] + image_tokens
        )

    def total(kind):
        if session and kind in counts and not counts[kind]["unknown"]:
            return counts[kind]["tokens"]
        return None

    return dict(
        session=session,
        text=result,
        encoding=name if engine else None,
        visionTokens=image_tokens if session and not unknown_images else None,
        modelOutput=total("response"),
        toolInputs=total("toolInput"),
    )
