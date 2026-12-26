"""Run shared composition frames inside one isolated ULoop command."""

import base64, json
from pathlib import Path
from adapters import assemble
from composition_plan import operations, unity_path
from duo import PROJECTS, call
from unity_capture import wait_editor


class EditorUnavailable(RuntimeError):
    pass


def encode(values):
    return "\t".join(base64.b64encode(str(v).encode()).decode() for v in values)


def source(folder):
    scale = "var scale = float.Parse(job[8], System.Globalization.CultureInfo.InvariantCulture);"
    code = assemble("ugui", scale)
    start = code.index("//BEGIN_INPUT")
    end = code.index("//END_INPUT")
    code = (
        code[:start]
        + """
var jobs = System.IO.File.ReadAllLines("""
        + json.dumps((folder / "jobs").as_posix())
        + """);
for (int i = 0; i < jobs.Length; ++i)
{
    var job = jobs[i].Split('\\t');
    for (int j=0; j<job.Length; ++j)
        job[j] = System.Text.Encoding.UTF8.GetString(System.Convert.FromBase64String(job[j]));
    var size = new Vector2Int(int.Parse(job[1]), int.Parse(job[2]));
    var windowAsset = AssetDatabase.LoadAssetAtPath<GameObject>(job[0]);
    if (!windowAsset) throw new System.Exception("Missing host " + job[0]);
    var planFile = job[5];
    var destination = job[6];
    var inputFiles = System.IO.File.ReadAllLines(planFile + ".assets");
    System.IO.File.WriteAllLines(System.IO.Path.Combine(destination, i + ".deps"), AssetDatabase.GetDependencies(inputFiles,true));
"""
        + code[end:]
    )
    code = code.replace("__FILL__", 'job[7] == "1"').replace("__OUT__", "destination")
    code = code.replace(
        "__CONTENT__",
        Path(__file__).with_name("composition.cs.txt").read_text(encoding="utf8"),
    )
    return code.replace("__BODY__", '""')


def capture_batch(root, frames, folder):
    """Return pairs of PNG and bounds paths in input order. Caller owns folder."""
    if not frames:
        return []
    root = root.resolve()
    folder = folder.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    jobs = []
    for i, (host, data, w, h, ref, fill, *extra) in enumerate(frames):
        path = unity_path(root, host)
        plan = folder / f"{i}.ops"
        ops = operations(root, data, w, h, extra[0] if extra else None)
        assets = {path} | {op[2] for op in ops if op[0] in ("mount", "image")}
        Path(str(plan) + ".assets").write_text(
            "\n".join(sorted(assets)), encoding="utf8"
        )
        lines = [op[0] + "\t" + encode(op[1:]) for op in ops]
        plan.write_text("\n".join(lines), encoding="ascii")
        rw, rh = ref[::-1] if w >= h else ref
        from atlas_devices import scaling

        device = extra[0] if extra else {}
        if device.get("scaleMode") == "prefab":
            raise ValueError(
                "Specify an explicit canvas scale mode for editor comparisons"
            )
        scale, _ = scaling({}, w, h, (rw, rh), int(h / rh < w / rw), device)
        jobs.append(
            encode(
                [
                    path,
                    w,
                    h,
                    rw,
                    rh,
                    plan.as_posix(),
                    folder.as_posix(),
                    int(fill),
                    scale,
                ]
            )
        )
    (folder / "jobs").write_text("\n".join(jobs), encoding="ascii")
    script = folder / "preview.cs"
    script.write_text(source(folder), encoding="utf8")
    key = str(root)
    previous = PROJECTS.get(key)
    PROJECTS[key] = root
    try:
        error = wait_editor(key)
        if error:
            raise EditorUnavailable(error)
        call(key, "execute-dynamic-code", "--code-file", script)
    finally:
        if previous is None:
            PROJECTS.pop(key, None)
        else:
            PROJECTS[key] = previous
    pairs = [(folder / f"{i}.png", folder / f"{i}.json") for i in range(len(jobs))]
    if not all(p.is_file() for pair in pairs for p in pair):
        raise RuntimeError("Incomplete editor capture")
    return pairs
