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


def scrollbar(data, rects, value=None):
    handle = rects.get(data["m_HandleRect"]["fileID"])
    if handle is None:
        return
    direction = data.get("m_Direction", 0)
    axis = "xy"[direction // 2]
    size = max(0, min(1, data.get("m_Size", 0.2)))
    progress = max(0, min(1, float(data.get("m_Value", 0) if value is None else value)))
    steps = data.get("m_NumberOfSteps", 0) - 1
    if steps > 0:
        progress = round(progress * steps) / steps
    start = (1 - size) * (1 - progress if direction % 2 else progress)
    handle["m_AnchorMin"] = {"x": 0, "y": 0, axis: start}
    handle["m_AnchorMax"] = {"x": 1, "y": 1, axis: start + size}


def caption(data, components, fields):
    def target(field):
        return components.get(data.get(field, {}).get("fileID"))

    if "m_CaptionText" in data:
        options = data.get("m_Options", {})
        if isinstance(options, dict):
            options = options.get("m_Options", [])
        index = int(fields.get("value", data.get("m_Value", 0)))
        option = options[index] if options and 0 <= index < len(options) else {}
        label = target("m_CaptionText")
        if label is not None:
            label["m_text"] = option.get("m_Text", "")
        picture = target("m_CaptionImage")
        if picture is not None:
            sprite = option.get("m_Image") or {"fileID": 0}
            picture.update(m_Sprite=sprite, _visible=bool(sprite.get("fileID")))
    elif "m_TextComponent" in data:
        label = target("m_TextComponent")
        text = str(fields.get("inputText", data.get("m_Text") or ""))
        if data.get("m_InputType") == 2:
            code = data.get("m_AsteriskChar") or 42
            text = (chr(code) if isinstance(code, int) else str(code)) * len(text)
        if label is not None:
            label["m_text"] = text
    else:
        return
    hint = target("m_Placeholder")
    if hint is not None:
        hint["_visible"] = not option if "m_CaptionText" in data else not text
