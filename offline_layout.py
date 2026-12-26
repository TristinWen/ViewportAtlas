"""Linear UGUI group layout with authored LayoutElement constraints."""

HORIZONTAL = "30649d3a9faa99c48a7b1166b86bf2a0"
VERTICAL = "59f8146938fff824cb5fd77236b75775"


def merge_element(previous, component):
    """Resolve each supplied LayoutElement property independently by priority."""
    result = dict(previous)
    sources = dict(previous.get("_priorities", {}))
    priority = component.get("m_LayoutPriority", 1)
    for kind in ("Min", "Preferred", "Flexible"):
        for axis in ("Width", "Height"):
            field = "m_" + kind + axis
            value = component.get(field, -1)
            if value < 0:
                continue
            if (
                field not in sources
                or priority > sources[field]
                or (priority == sources[field] and value > result[field])
            ):
                result[field] = value
                sources[field] = priority
    result["_priorities"] = sources
    result["m_IgnoreLayout"] = bool(
        component.get("m_IgnoreLayout", 0) and previous.get("m_IgnoreLayout", 1)
    )
    return result


def constraints(group, rect, element, axis):
    label = ("Width", "Height")[axis]
    natural = max(0, rect["m_SizeDelta"]["xy"[axis]])
    if not group.get("m_ChildControl" + label, True):
        return natural, natural, 0, "sizeDelta"
    minimum = max(0, element.get("m_Min" + label, 0))
    pref = element.get("m_Preferred" + label, -1)
    preferred = max(minimum, natural if pref < 0 else pref)
    flex = max(0, element.get("m_Flexible" + label, 0))
    source = (
        "minimum"
        if preferred == minimum and pref < minimum
        else "sizeDelta"
        if pref < 0
        else "LayoutElement"
        if "m_Preferred" + label in element.get("_priorities", {})
        else "measured"
    )
    return minimum, preferred, flex, source


def child_scale(group, rect, axis):
    if not group.get(("m_ChildScaleWidth", "m_ChildScaleHeight")[axis]):
        return 1
    return abs(rect.get("m_LocalScale", {}).get("xy"[axis], 1))


def arrange(group, children, parent, scale, trace=None):
    """Return child rectangles in screen pixels, using Unity's bottom-left origin."""
    if not children:
        return {}
    if "m_CellSize" in group:
        return grid_layout(group, children, parent, scale)
    vertical = group["m_Script"]["guid"] == VERTICAL
    if group.get("m_ReverseArrangement"):
        children = children[::-1]
    pad = group.get("m_Padding", {})
    alignment = group.get("m_ChildAlignment", 0)
    result = {key: list(parent) for key, _, _ in children}
    for axis, label in enumerate(("Width", "Height")):
        main = axis == int(vertical)
        start, end = (("Left", "Right"), ("Top", "Bottom"))[axis]
        offset = pad.get("m_" + start, 0) * scale
        available = parent[2 + axis] - offset - pad.get("m_" + end, 0) * scale
        align = (alignment // 3 if axis else alignment % 3) * 0.5
        control = group.get("m_ChildControl" + label, True)
        expand = group.get("m_ChildForceExpand" + label, True)
        spacing = group.get("m_Spacing", 0) * scale
        specs = []
        transforms = {}
        for key, rect, element in children:
            minimum, preferred, flex, source = constraints(group, rect, element, axis)
            if trace is not None:
                trace.setdefault(key, {})[label.lower()] = dict(
                    minimum=minimum,
                    preferred=preferred,
                    flexible=flex,
                    source=source,
                    forceExpand=bool(expand),
                )
            factor = child_scale(group, rect, axis)
            pivot = rect.get("m_Pivot", {}).get("xy"[axis], 0.5)
            transforms[key] = (factor, 1 - pivot if axis else pivot)
            specs.append(
                (
                    key,
                    minimum * scale * factor,
                    preferred * scale * factor,
                    max(int(expand), flex) * factor,
                )
            )
        low, high, weight = (sum(values) for values in list(zip(*specs))[1:])
        room = available - spacing * (len(specs) - 1)
        ratio = max(0, min(1, (room - low) / (high - low))) if high > low else 0
        extra = max(0, room - high)
        if main and not weight:
            offset += (room - max(low, min(room, high))) * align
        for key, minimum, preferred, flex in specs:
            if main:
                cell = (
                    minimum
                    + ratio * (preferred - minimum)
                    + (extra * flex / weight if weight else 0)
                )
                size = cell if control else preferred
                pos = offset + (cell - size) * align
                offset += cell + spacing
            else:
                size = (
                    max(minimum, available if flex else min(preferred, available))
                    if control
                    else preferred
                )
                pos = offset + (available - size) * align
            factor, pivot = transforms[key]
            raw = size / factor if factor else 0
            pos += (size - raw) * pivot
            size = raw
            result[key][axis] = parent[axis] + (parent[3] - pos - size if axis else pos)
            result[key][axis + 2] = size
            if trace is not None:
                trace[key][label.lower()]["allocated"] = size / scale
    return result


def fit_group(group, children, box, pivot, fitter, scale):
    """Compute group minimum or preferred extent before positioning children."""
    if "m_CellSize" in group:
        return grid_layout(group, children, box, scale, pivot, fitter)
    result = list(box)
    padding = group.get("m_Padding", {})
    for axis, label in enumerate(("Width", "Height")):
        mode = fitter.get(("m_HorizontalFit", "m_VerticalFit")[axis], 0)
        if not mode:
            continue
        sizes = []
        for _, rect, element in children:
            minimum, preferred, _, _ = constraints(group, rect, element, axis)
            natural = minimum if mode == 1 else preferred
            sizes.append(max(0, natural) * child_scale(group, rect, axis))
        sides = (("Left", "Right"), ("Top", "Bottom"))[axis]
        total = sum(padding.get("m_" + side, 0) for side in sides)
        if axis == int(group["m_Script"]["guid"] == VERTICAL):
            total += sum(sizes) + max(0, len(sizes) - 1) * group.get("m_Spacing", 0)
        else:
            total += max(sizes, default=0)
        extent = total * scale
        result[axis] += (box[axis + 2] - extent) * pivot["xy"[axis]]
        result[axis + 2] = extent
    return result


def aspect_box(data, box, parent, pivot):
    mode = data.get("m_AspectMode", 0)
    ratio = data.get("m_AspectRatio", 1)
    if not mode or ratio <= 0:
        return box
    x, y, w, h = box
    if mode in (3, 4):
        x, y, w, h = parent
        width = (min if mode == 3 else max)(w, h * ratio)
        height = width / ratio
    else:
        width, height = (w, w / ratio) if mode == 1 else (h * ratio, h)
    return (x + (w - width) * pivot["x"], y + (h - height) * pivot["y"], width, height)


def grid_layout(group, children, box, scale, pivot=None, fitter=None):
    """Resolve grid dimensions and slots, including partially filled final rows."""
    from math import ceil, sqrt

    n = len(children)
    cells = [group["m_CellSize"][k] * scale for k in "xy"]
    gaps = [group["m_Spacing"][k] * scale for k in "xy"]
    pad = group.get("m_Padding", {})
    l, r, t, b = [
        pad.get("m_" + k, 0) * scale for k in ("Left", "Right", "Top", "Bottom")
    ]
    room = [box[2] - l - r, box[3] - t - b]

    def capacity(axis):
        stride = cells[axis] + gaps[axis]
        return (
            max(1, int((room[axis] + gaps[axis] + 0.001) // stride))
            if stride > 0
            else max(n, 1)
        )

    axis = group.get("m_StartAxis", 0)
    constraint = group.get("m_Constraint", 0)
    count = max(1, group.get("m_ConstraintCount", 1))
    if constraint == 1:
        cols, rows = count, ceil(n / count)
    elif constraint == 2:
        cols, rows = ceil(n / count), count
    elif axis:
        rows = capacity(1)
        cols = ceil(n / rows)
    else:
        cols = capacity(0)
        rows = ceil(n / cols)

    def extent(i, num):
        return cells[i] * num + gaps[i] * max(0, num - 1)

    if fitter is not None:
        result = list(box)
        for i, key in enumerate(("m_HorizontalFit", "m_VerticalFit")):
            if not fitter.get(key):
                continue
            amount = (cols, rows)[i]
            if not constraint:
                # Vertical layout input uses the width *after* horizontal fit.
                # StartAxis affects slot order only, not preferred height.
                if i == 0:
                    amount = min(1, n) if fitter[key] == 1 else ceil(sqrt(n))
                else:
                    amount = ceil(n / capacity(0))
            size = (l + r, t + b)[i] + extent(i, amount)
            result[i] += (result[i + 2] - size) * pivot["xy"[i]]
            result[i + 2] = size
            room[i] = size - (l + r, t + b)[i]
        return result
    cols, rows = min(cols, n), min(rows, n)
    align = group.get("m_ChildAlignment", 0)
    x0 = box[0] + l + (room[0] - extent(0, cols)) * (align % 3) / 2
    y0 = box[1] + box[3] - t - (room[1] - extent(1, rows)) * (align // 3) / 2
    corner = group.get("m_StartCorner", 0)
    slots = {}
    for j, (key, _, _) in enumerate(children):
        x, y = divmod(j, rows) if axis else (j % cols, j // cols)
        if corner & 1:
            x = cols - 1 - x
        if corner & 2:
            y = rows - 1 - y
        slots[key] = (
            x0 + x * (cells[0] + gaps[0]),
            y0 - y * (cells[1] + gaps[1]) - cells[1],
            *cells,
        )
    return slots
