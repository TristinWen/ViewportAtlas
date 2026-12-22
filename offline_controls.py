"""Static visual state for UGUI controls. No events or scripts run."""


def slider(data, rects, images, value=None):
    low, high = data.get("m_MinValue", 0), data.get("m_MaxValue", 1)
    raw = data.get("m_Value", 0) if value is None else float(value)
    if data.get("m_WholeNumbers"):
        raw = round(raw)
    amount = max(0, min(1, (raw - low) / (high - low))) if high > low else 0
    direction = data.get("m_Direction", 0)
    axis = "xy"[direction // 2]
    for key in ("m_FillRect", "m_HandleRect"):
        rect = rects.get(data.get(key, {}).get("fileID"))
        if rect is None:
            continue
        minimum = {"x": 0, "y": 0}
        maximum = {"x": 1, "y": 1}
        if key == "m_HandleRect":
            minimum[axis] = maximum[axis] = 1 - amount if direction % 2 else amount
        else:
            graphic = next(iter(images.get(rect["m_GameObject"]["fileID"], [])), {})
            if graphic.get("m_Type") == 3:
                graphic["m_FillAmount"] = amount
            elif direction % 2:
                minimum[axis] = 1 - amount
            else:
                maximum[axis] = amount
        rect["m_AnchorMin"], rect["m_AnchorMax"] = minimum, maximum


def tint(data, graphic, state):
    field = {
        "normal": "m_NormalColor",
        "pressed": "m_PressedColor",
        "disabled": "m_DisabledColor",
        "highlighted": "m_HighlightedColor",
        "selected": "m_SelectedColor",
    }[state]
    colors = data["m_Colors"]
    factor = colors.get("m_ColorMultiplier", 1)
    graphic["_tint"] = {k: colors[field][k] * factor for k in "rgba"}
