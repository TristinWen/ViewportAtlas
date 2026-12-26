"""Validate Orbit results from the operating system / Python matrix."""

from pathlib import Path
from PIL import Image, ImageChops, ImageStat
import sys, json


def compare(base, dest, expected):
    suites = sorted(base.glob("*/suite.json"))
    if len(suites) != expected:
        raise ValueError("Missing acceptance output")

    def index(path):
        return {
            (r["case"], f"{r['width']}x{r['height']}"): path.parent
            / r["case"]
            / f"{r['width']}x{r['height']}"
            for r in json.loads(path.read_bytes())
        }

    reference = index(suites[0])
    dest.mkdir(parents=True, exist_ok=True)
    metrics = {}
    if not reference:
        raise ValueError("Empty matrix")
    for path in suites[1:]:
        current = index(path)
        if reference.keys() != current.keys():
            raise ValueError("Matrix scope mismatch")
        for pair, base_frame in reference.items():
            target = current[pair]

            def geometry(folder):
                return {
                    n["path"]: n["rect"]
                    for n in json.loads((folder / "offline.json").read_bytes())["nodes"]
                }

            a, b = map(geometry, [base_frame, target])
            if a.keys() != b.keys():
                raise ValueError("Node identity mismatch")
            edge = max(abs(x - y) for k in a for x, y in zip(a[k], b[k], strict=True))
            slug = "-".join([path.parent.name, *pair])
            with (
                Image.open(base_frame / "offline.png") as left,
                Image.open(target / "offline.png") as right,
            ):
                diff = ImageChops.difference(left.convert("RGB"), right.convert("RGB"))
                mae = sum(ImageStat.Stat(diff).mean) / 3
                failure = edge > 1 or mae > 1
                if failure:
                    diff.point(lambda x: min(x * 5, 255)).save(dest / (slug + ".png"))
                metrics[slug] = dict(edge=edge, mae=mae, failed=failure)
    print(json.dumps(metrics))
    (dest / "parity.json").write_text(json.dumps(metrics, indent=2), encoding="utf8")
    return any(r["failed"] for r in metrics.values())


if __name__ == "__main__":
    raise SystemExit(
        int(compare(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3])))
    )
