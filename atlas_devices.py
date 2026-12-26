"""Deterministic device selection, scaling, overlay bounds and override predicates."""

from math import isfinite


def _profile(config):
    name = config.get("profile")
    if name is None:
        return {}
    profile = config.get("profiles", {}).get(name)
    if isinstance(profile, list):
        return dict(sizes=profile)
    if not isinstance(profile, dict):
        raise ValueError(f"Unknown device profile: {name}")
    return profile


def profile_sizes(config):
    values = _profile(config).get("sizes", config.get("sizes"))
    if (
        not isinstance(values, list)
        or not values
        or not all(isinstance(v, str) for v in values)
    ):
        raise ValueError("Expected non-empty device sizes")
    return list(dict.fromkeys(values))


def device_for(config, w, h):
    result = {}
    for source in (config, _profile(config)):
        result.update(source.get("device", {}))
        result.update(source.get("devices", {}).get(f"{w}x{h}", {}))
    if "profile" in config:
        result["profile"] = config["profile"]
    return result


def _numeric(value, positive=False):
    if (
        type(value) not in (int, float)
        or not isfinite(value)
        or (positive and value <= 0)
    ):
        raise ValueError("Expected finite device value")
    return value


def _vector(value, count=4):
    if not isinstance(value, (list, tuple)) or len(value) != count:
        raise ValueError("Invalid device vector")
    return [_numeric(n) for n in value]


def device_bounds(device, w, h):
    left, top, right, bottom = _vector(device.get("safeInsets", [0] * 4))
    if min(left, top, right, bottom) < 0 or left + right >= w or top + bottom >= h:
        raise ValueError("Invalid safeInsets for device")
    occlusions, types = [], []
    boxes = list(device.get("occlusions", []))
    if "hinge" in device:
        boxes.append(dict(kind="hinge", rect=device["hinge"]))
    if "keyboardHeight" in device:
        amount = _numeric(device["keyboardHeight"])
        if not 0 <= amount <= h:
            raise ValueError("Invalid keyboardHeight")
        if amount:
            boxes.append(dict(kind="keyboard", rect=[0, h - amount, w, amount]))
    for window in device.get("floatingWindows", []):
        boxes.append(dict(kind="floating", rect=window))
    if "splitViewport" in device:
        x, y, a, b = _vector(device["splitViewport"])
        if min(x, y) < 0 or min(a, b) <= 0 or x + a > w or y + b > h:
            raise ValueError("Invalid splitViewport")
        for rect in (
            [0, 0, w, y],
            [0, y + b, w, h - y - b],
            [0, y, x, b],
            [x + a, y, w - x - a, b],
        ):
            if min(rect[2:]) > 0:
                boxes.append(dict(kind="split", rect=rect))
    if len(boxes) > 32:
        raise ValueError("Too many occlusion regions")
    for region in boxes:
        box = region.get("rect") if isinstance(region, dict) else region
        x, y, a, b = _vector(box)
        if min(a, b) <= 0:
            raise ValueError("Invalid occlusion size")
        occlusions.append([x, y, a, b])
        types.append(
            region.get("kind", "overlay") if isinstance(region, dict) else "overlay"
        )
    if any(not isinstance(k, str) or len(k) > 80 for k in types):
        raise ValueError("Invalid occlusion kind")
    return dict(
        safeRect=[left, top, w - left - right, h - top - bottom],
        occlusions=occlusions,
        occlusionTypes=types,
        profile=device.get("profile"),
        family=device.get("family"),
    )


def scaling(scaler, w, h, reference=None, match=0, device=None):
    device = device or {}
    reference = device.get("reference", reference)
    if isinstance(reference, str):
        reference = list(map(int, reference.lower().split("x")))
    mode = device.get("scaleMode", "external" if reference else "prefab")
    if mode not in {"prefab", "external", "expand", "shrink", "match", "physical"}:
        raise ValueError("Unknown scaleMode")
    if match and not reference and "scaleMode" not in device:
        raise ValueError("--match requires --reference")
    ref = scaler.get("m_ReferenceResolution", {})
    prefab = [ref.get("x", 800), ref.get("y", 600)]
    ppu = _numeric(scaler.get("m_ReferencePixelsPerUnit", 100), True)
    details = dict(source=mode, referencePixelsPerUnit=ppu)
    if mode == "prefab":
        code = scaler.get("m_UiScaleMode", 0)
        if code == 0:
            value = _numeric(scaler.get("m_ScaleFactor", 1), True)
            return value, dict(details, mode="constant", scale=value)
        if code not in (1, 2):
            raise ValueError("Unsupported CanvasScaler mode")
        mode = (
            "physical"
            if code == 2
            else ("match", "expand", "shrink")[scaler.get("m_ScreenMatchMode", 0)]
        )
        reference = prefab
        match = scaler.get("m_MatchWidthOrHeight", 0)
    else:
        if mode == "external" and not reference:
            raise ValueError("External canvas requires reference")
        reference = reference or prefab
        match = device.get("match", match)
    if mode == "physical":
        units = ("cm", "mm", "inch", "pt", "pica")
        unit = device.get("unit", units[scaler.get("m_PhysicalUnit", 3)])
        per_inch = dict(cm=2.54, mm=25.4, inch=1, pt=72, pica=6)
        if unit not in per_inch:
            raise ValueError("Invalid physical unit")
        estimated = device.get("dpi", 0) in (0, None)
        dpi = _numeric(
            scaler.get("m_FallbackScreenDPI", 96) if estimated else device["dpi"], True
        )
        value = dpi / per_inch[unit]
        ppu *= per_inch[unit] / _numeric(scaler.get("m_DefaultSpriteDPI", 96), True)
        details.update(
            unit=unit, dpi=dpi, estimated=estimated, referencePixelsPerUnit=ppu
        )
    else:
        rx, ry = _vector(reference, 2)
        if min(rx, ry) <= 0 or not 0 <= _numeric(match) <= 1:
            raise ValueError("Invalid reference or match")
        x, y = w / rx, h / ry
        value = (
            min(x, y)
            if mode == "expand"
            else max(x, y)
            if mode == "shrink"
            else x ** (1 - match) * y**match
        )
        details.update(reference=[rx, ry], match=match)
    return _numeric(value, True), dict(details, mode=mode, scale=value)


def condition(when):
    numeric = (
        "width",
        "height",
        "minWidth",
        "maxWidth",
        "minHeight",
        "maxHeight",
        "minAspect",
        "maxAspect",
    )
    if not isinstance(when, dict) or set(when) - set(numeric) - {
        "orientation",
        "family",
        "breakpoint",
    }:
        raise ValueError("Invalid override condition")
    if when.get("orientation", "portrait") not in ("portrait", "landscape"):
        raise ValueError("Invalid orientation")
    for field in numeric:
        if field in when:
            _numeric(when[field], True)
            if field in ("width", "height") and type(when[field]) is not int:
                raise ValueError("Expected integer dimensions")
    for field in ("family", "breakpoint"):
        if field in when and (not isinstance(when[field], str) or not when[field]):
            raise ValueError("Invalid device condition")
    return when


def matches(when, w, h, device=None):
    device = device or {}
    values = dict(
        width=w,
        height=h,
        aspect=w / h,
        orientation="landscape" if w >= h else "portrait",
        family=device.get("family"),
        breakpoint=device.get("breakpoint"),
    )
    for key, value in condition(when).items():
        if key.startswith(("min", "max")):
            n = values[key[3:].lower()]
            if n < value if key.startswith("min") else n > value:
                return False
        elif values[key] != value:
            return False
    return True


def ordered(rules):
    def priority(rule):
        if not isinstance(rule, dict):
            raise ValueError("Expected override object")
        return _numeric(rule.get("priority", 0))

    return sorted(rules, key=priority)


def find_breakpoint(test, min_width, max_width, height, samples=12):
    """Bracket the first sampled failure and refine it to adjacent integer widths."""
    if any(type(x) is not int for x in (min_width, max_width, height, samples)) or not (
        0 < min_width <= max_width and height > 0 and 2 <= samples <= 128
    ):
        raise ValueError("Invalid breakpoint search")
    seen = {}

    def failed(w):
        if w not in seen:
            seen[w] = bool(test(w, height))
        return seen[w]

    lo = None
    for i in range(samples):
        width = min_width + (max_width - min_width) * i // (samples - 1)
        if failed(width):
            while lo is not None and width - lo > 1:
                mid = (width + lo) // 2
                if failed(mid):
                    width = mid
                else:
                    lo = mid
            return dict(
                failure=[width, height],
                previousPass=[lo, height] if lo else None,
                sampled=len(seen),
            )
        lo = width
    return dict(failure=None, sampled=len(seen))
