"""Run shared composition frames inside one isolated ULoop command."""

import base64, json
from pathlib import Path
from adapters import assemble
from composition_plan import operations, unity_path
from duo import ProjectContext, call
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
var originalScene = SceneManager.GetActiveScene();
var initialDirty = originalScene.isDirty;
var originalScenes = EditorSceneManager.previewSceneCount;
var originalSelection = Selection.activeInstanceID;
var depCache = new System.Collections.Generic.Dictionary<string,string[]>();
var jobs = System.IO.File.ReadAllLines("""
        + json.dumps((folder / "jobs").as_posix())
        + """);
for (int i = 0; i < jobs.Length; ++i)
{
    var job = jobs[i].Split('\\t');
    for (int j=0; j<job.Length; ++j)
        job[j] = System.Text.Encoding.UTF8.GetString(System.Convert.FromBase64String(job[j]));
    if (!string.Equals(System.IO.Path.GetFullPath(Application.dataPath),System.IO.Path.GetFullPath(job[9]),
        Application.platform == RuntimePlatform.WindowsEditor ? System.StringComparison.OrdinalIgnoreCase : System.StringComparison.Ordinal))
        throw new System.InvalidOperationException("Editor project mismatch");
    if (EditorApplication.isPlayingOrWillChangePlaymode || EditorApplication.isUpdating || EditorApplication.isCompiling)
        throw new System.InvalidOperationException("Editor state changed");
    var size = new Vector2Int(int.Parse(job[1]), int.Parse(job[2]));
    var windowAsset = AssetDatabase.LoadAssetAtPath<GameObject>(job[0]);
    if (!windowAsset) throw new System.Exception("Missing host " + job[0]);
    var planFile = job[5];
    var destination = job[6];
    var inputFiles = System.IO.File.ReadAllLines(planFile + ".assets");
    var depKey = string.Join("\\n",inputFiles);
    if (!depCache.TryGetValue(depKey, out var dependencies))
    {
        dependencies = AssetDatabase.GetDependencies(inputFiles,true);
        depCache[depKey] = dependencies;
    }
    System.IO.File.WriteAllLines(System.IO.Path.Combine(destination, i + ".deps"), dependencies);
"""
        + code[end:]
    )
    code = code.replace("__FILL__", 'job[7] == "1"').replace("__OUT__", "destination")
    code = code.replace(
        "__CONTENT__",
        Path(__file__).with_name("composition.cs.txt").read_text(encoding="utf8"),
    )
    # Treat output as provisional until the editor confirms successful cleanup.
    code = code.replace(
        "var changes = 0;",
        "var changes = 0; var observed = new System.Collections.Generic.List<RectTransform>();",
    )
    code = code.replace(
        "var target = FindNode(owner, argsUI[1]);",
        "var target = FindNode(owner, argsUI[1]); if (!observed.Contains(target)) observed.Add(target);",
    )
    cleanup = """
        if (RenderTexture.active != previous || EditorSceneManager.previewSceneCount != originalScenes ||
            SceneManager.GetActiveScene() != originalScene || originalScene.isDirty != initialDirty ||
            Selection.activeInstanceID != originalSelection)
            throw new System.InvalidOperationException("Editor context changed during preview");
"""
    release = "if (frame) RenderTexture.ReleaseTemporary(frame);"
    code = code.replace(release, release + cleanup)
    receipt = r"""
        var properties = new System.Collections.Generic.List<string>();
        foreach (var item in observed)
        {
            if (!item) continue;
            var full = item.name;
            for (var up=item.parent; up && up!=root && up!=canvasRect; up=up.parent)
                full = up.name+"/"+full;
            var id = System.Convert.ToBase64String(System.Text.Encoding.UTF8.GetBytes(full));
            var layout = item.GetComponent<LayoutGroup>();
            var linearLayout = layout as HorizontalOrVerticalLayoutGroup;
            var group = item.GetComponent<CanvasGroup>();
            var controlUI = item.GetComponent<Selectable>();
            var textUI = item.GetComponent<Text>();
            var labelUI = item.GetComponent("TextMeshProUGUI");
            var fontUI = textUI ? (float)textUI.fontSize : (labelUI ? System.Convert.ToSingle(labelUI.GetType().GetProperty("fontSize").GetValue(labelUI),culture) : 0f);
            var pad = layout ? layout.padding : new RectOffset();
            properties.Add(string.Format(culture,
                "{{\"path\":\"{0}\",\"active\":{1},\"fontSize\":{2:R},\"groupAlpha\":{3:R},\"interactable\":{4},\"spacing\":{5:R},\"padding\":[{6},{7},{8},{9}],\"anchoredPosition\":[{10:R},{11:R}],\"sizeDelta\":[{12:R},{13:R}]}}",
                id,item.gameObject.activeSelf?"true":"false",fontUI,group?group.alpha:1f,controlUI?(controlUI.interactable?"true":"false"):"null",
                linearLayout?linearLayout.spacing:0f,pad.left,pad.top,pad.right,pad.bottom,
                item.anchoredPosition.x,item.anchoredPosition.y,item.sizeDelta.x,item.sizeDelta.y));
        }
        var evidence = string.Format(culture,
            ",\"editor\":{{\"version\":\"{0}\",\"platform\":\"{1}\",\"colorSpace\":\"{2}\",\"reference\":[{3},{4}],\"fillRoot\":{5},\"scale\":{6:R},\"rootSize\":[{7:R},{8:R}],\"context\":\"isolated-preview\"}}}}",
            Application.unityVersion,EditorUserBuildSettings.activeBuildTarget,QualitySettings.activeColorSpace,
            job[3],job[4],job[7]=="1"?"true":"false",scale,root.rect.width,root.rect.height);
        sample = sample.Substring(0,sample.Length-1)+",\"properties\":["+string.Join(",",properties)+"]"+evidence;
"""
    code = code.replace(
        "System.IO.File.WriteAllText(", receipt + "        System.IO.File.WriteAllText("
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
                    (root / "Assets").as_posix(),
                ]
            )
        )
    (folder / "jobs").write_text("\n".join(jobs), encoding="ascii")
    script = folder / "preview.cs"
    script.write_text(source(folder), encoding="utf8")
    key = str(root)
    with ProjectContext.from_projects({key: root}).activate():
        error = wait_editor(key)
        if error:
            raise EditorUnavailable(error)
        call(key, "execute-dynamic-code", "--code-file", script)
    pairs = [(folder / f"{i}.png", folder / f"{i}.json") for i in range(len(jobs))]
    if not all(p.is_file() for pair in pairs for p in pair):
        raise RuntimeError("Incomplete editor capture")
    return pairs
