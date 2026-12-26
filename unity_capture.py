"""Unity-only bridge shared by legacy reports and the CLI."""

import json
import tempfile
from pathlib import Path
from adapters import adapter_for
from duo import call
from settings import current


def source(row, folder, sizes=None, *, context=None):
    profile = context.profile if context else current()
    active = profile.active
    defaults = list(profile.sizes.values())
    sizes = sizes or defaults
    code = adapter_for(row).source(row, folder)
    code = code.replace(
        "__RESOLUTIONS__", ",".join(f"new Vector2Int({w},{h})" for w, h in sizes)
    )
    code = code.replace(
        "__MODES__",
        ",".join(
            map(
                str,
                active["variants"]
                if defaults == sizes
                else [int(w > h) for w, h in sizes],
            )
        ),
    )
    code = code.replace("__RW__", str(active["ref"][0])).replace(
        "__RH__", str(active["ref"][1])
    )
    return code


def wait_editor(project, timeout=60, *, context=None):
    import time

    deadline = time.monotonic() + timeout
    while True:
        try:
            status = call(project, "status", context=context)
        except RuntimeError as exc:
            try:
                status = json.loads(str(exc))
            except ValueError:
                raise exc
        from duo import PROJECTS

        projects = dict(context.projects) if context else PROJECTS
        actual = status.get("ProjectPath")
        if (
            actual
            and project in projects
            and Path(actual).resolve() != Path(projects[project]).resolve()
        ):
            return "Editor project mismatch"
        if status.get("IsPlaying") or status.get("UnityProcessRunning") is False:
            return "需打开对应 Unity 项目并保持编辑模式"
        if (
            status.get("Ready")
            and not status.get("IsCompiling")
            and not status.get("IsUpdating")
            and status.get("IsPlaying") is False
        ):
            return ""
        if time.monotonic() >= deadline:
            return str(
                status.get("Message") or status.get("State") or "编辑器尚未就绪"
            )[:200]
        time.sleep(3)


def execute(row, folder, sizes=None, *, context=None):
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / "preview.cs"
        file.write_text(source(row, folder, sizes, context=context), encoding="utf8")
        call(
            row["project"], "execute-dynamic-code", "--code-file", file, context=context
        )
