"""Linear UGUI group layout with authored LayoutElement constraints."""

HORIZONTAL = "30649d3a9faa99c48a7b1166b86bf2a0"
VERTICAL = "59f8146938fff824cb5fd77236b75775"


def arrange(group, children, parent, scale):
    """Return child rectangles in screen pixels, using Unity's bottom-left origin."""
    if not children:
        return {}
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
        for key, rect, element in children:
            natural = rect["m_SizeDelta"]["xy"[axis]]
            if control:
                minimum = max(0, element.get("m_Min" + label, 0))
                pref = element.get("m_Preferred" + label, -1)
                preferred = max(minimum, natural if pref < 0 else pref)
                flex = element.get("m_Flexible" + label, 0)
            else:
                minimum = preferred = max(0, natural)
                flex = 0
            specs.append(
                (key, minimum * scale, preferred * scale, max(int(expand), flex))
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
            result[key][axis] = parent[axis] + (parent[3] - pos - size if axis else pos)
            result[key][axis + 2] = size
    return result


def fit_group(group, children, box, pivot, fitter, scale):
    """Compute group minimum or preferred extent before positioning children."""
    result = list(box)
    padding = group.get("m_Padding", {})
    for axis, label in enumerate(("Width", "Height")):
        mode = fitter.get(("m_HorizontalFit", "m_VerticalFit")[axis], 0)
        if not mode:
            continue
        sizes = []
        for _, rect, element in children:
            natural = rect["m_SizeDelta"]["xy"[axis]]
            if group.get("m_ChildControl" + label, True):
                minimum = max(0, element.get("m_Min" + label, 0))
                preferred = element.get("m_Preferred" + label, -1)
                natural = (
                    minimum
                    if mode == 1
                    else max(minimum, natural if preferred < 0 else preferred)
                )
            sizes.append(max(0, natural))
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
