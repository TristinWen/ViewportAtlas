"""Reproduce, correct and recheck a single authored Orbit placement offline."""

from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from atlas_checks import review
from atlas_guard import protect
from atlas_suite import execute, read
from project_rules import save


def repair_demo(root, output):
    """Apply isolated frame overrides without changing the example project."""
    root = Path(root).resolve()
    output = protect(root, Path(output), tree=True)
    if output.is_relative_to(root):
        raise ValueError("Choose a separate demo output")
    config = read(root / "suite.json")
    case = config["cases"][0]
    size = config["sizes"][0]
    config.update(sizes=[size], cases=[case])
    target = "Orbit/Launch"
    results = []
    images = []
    with TemporaryDirectory() as folder:
        manifest = Path(folder) / "orbit-repair.json"
        for shift in (206, 0):
            # Launch artwork and its caption are authored as adjacent siblings.
            case["data"] = dict(
                overrides=[
                    dict(path="Launch", anchoredPosition=[-30 + shift, 60]),
                    dict(path="Label", anchoredPosition=[-68 + shift, 60]),
                ]
            )
            save(manifest, config)
            stats = execute(root, manifest, output, backend="offline")
            summary = review(output, {}, True)
            frame = output / case["id"] / size
            with Image.open(frame / "offline.png") as source:
                images.append(source.convert("RGB"))
            nodes = read(frame / "offline.json")["nodes"]
            launch = next(node for node in nodes if node["path"] == target)
            issues = [
                issue["kind"]
                for issue in read(output / "issues.json")
                if issue["path"] == target and issue["kind"] in ("bounds", "offscreen")
            ]
            results.append(
                dict(
                    rect=launch["rect"],
                    issues=issues,
                    rendered=stats["offlineRendered"],
                )
            )
    if "offscreen" not in results[0]["issues"] or results[1]["issues"]:
        raise ValueError("Orbit placement regression could not be verified")
    before, after = images
    pair = Image.new(
        "RGB", (before.width + after.width + 2, before.height), (50, 80, 95)
    )
    pair.paste(before, (0, 0))
    pair.paste(after, (before.width + 2, 0))
    evidence = protect(root, output / "repair.png")
    pair.save(evidence)
    result = dict(
        path=target,
        size=size,
        before=results[0],
        after=results[1],
        verified=True,
        comparison=str(evidence),
    )
    save(protect(root, output / "repair.json"), result)
    return dict(summary, repair=result, rendered=sum(r["rendered"] for r in results))
