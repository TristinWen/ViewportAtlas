"""Capture a screen profile in isolated Unity preview scenes with offline mock inputs."""

import json


def mock_code(data):
    quote = json.dumps
    statements = []

    def bind(owner, name, fields):
        statements.append("{ var target = locate(" + owner + "," + quote(name) + ");")
        if "groupAlpha" in fields:
            alpha = float(fields["groupAlpha"])
            if not 0 <= alpha <= 1:
                raise ValueError("groupAlpha must be between zero and one")
            statements.append(
                "var group = target.GetComponent<CanvasGroup>(); "
                "if (!group) group = target.gameObject.AddComponent<CanvasGroup>(); "
                f"group.enabled = true; group.alpha = {alpha}f;"
            )
            if "ignoreParentGroups" in fields:
                statements.append(
                    "group.ignoreParentGroups = "
                    + quote(bool(fields["ignoreParentGroups"]))
                    + ";"
                )
        if "active" in fields:
            statements.append(
                "target.gameObject.SetActive(" + quote(bool(fields["active"])) + ");"
            )
        if "text" in fields:
            statements.append(
                'var label = target.GetComponent<Graphic>(); label.GetType().GetProperty("text").SetValue(label,'
                + quote(str(fields["text"]))
                + ");"
            )
        if "image" in fields:
            statements.append(
                "var asset = "
                + quote(fields["image"])
                + "; var image = target.GetComponent<Image>();"
            )
            statements.append(
                "if (image) { image.sprite = AssetDatabase.LoadAssetAtPath<Sprite>(asset); if (!image.sprite) throw new System.Exception(asset); } else { var raw = target.GetComponent<RawImage>(); raw.texture = AssetDatabase.LoadAssetAtPath<Texture2D>(asset); if (!raw.texture) throw new System.Exception(asset); }"
            )
        statements.append("}")

    for name, fields in data.get("nodes", {}).items():
        bind("root", name, fields)
    for spec in data.get("repeaters", []):
        statements.append(
            "{ var holder = locate(root,"
            + quote(spec["container"])
            + "); var template = AssetDatabase.LoadAssetAtPath<GameObject>("
            + quote(spec["template"])
            + ");"
        )
        for i, fields in enumerate(spec["items"]):
            statements.append(
                '{ var entry = UnityEngine.Object.Instantiate(template, holder, false); entry.name = "[%d]/" + template.name; entry.SetActive(true);'
                % i
            )
            for name, value in fields.items():
                bind(
                    "entry.transform",
                    name,
                    value if isinstance(value, dict) else {"text": value},
                )
            statements.append("}")
        statements.append("}")
    return "\n".join(statements)


def capture(root, host, data, folder, fill=False):
    from native_batch import capture_batch
    from settings import ACTIVE, SIZES
    from tempfile import TemporaryDirectory
    from pathlib import Path
    import shutil

    frames = [(host, data, w, h, ACTIVE["ref"], fill) for w, h in SIZES.values()]
    folder.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp:
        for pair in capture_batch(root, frames, Path(tmp)):
            for file in pair:
                shutil.copyfile(file, folder / file.name)
