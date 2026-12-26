"""Validate legacy UGUI bindings before moving pure data to a private recipe."""

from atlas_devices import device_for
from atlas_scenarios import store_recipe
from offline_ui import Preview
from project_rules import ProjectRules, load


def translate(options):
    supported = {"activate", "texts", "fillRoot", "reference", "match"}
    metadata = {"author", "layout", "body", "role", "needs", "minGraphics", "embedded"}
    unknown = sorted(set(options) - supported - metadata)
    nodes = {}
    activate = options.get("activate", [])
    texts = options.get("texts", {})
    if not isinstance(activate, list) or not isinstance(texts, dict):
        raise ValueError("Expected UGUI activate array and texts object")
    for path in activate:
        if not isinstance(path, str) or not path:
            raise ValueError("Invalid activation target")
        nodes[path] = {"active": True}
    for path, value in texts.items():
        if not isinstance(value, str) or "${" in value:
            raise ValueError("Review non-literal binding before migrating")
        nodes.setdefault(path, {})["text"] = value
    if not nodes:
        raise ValueError("No supported bindings for this host")
    return dict(nodes=nodes), unknown


def run(args, root, config):
    selected = [c for c in config["cases"] if c["id"] == args.case]
    if len(selected) != 1:
        raise ValueError("Choose one project case")
    case = selected[0]
    host = case["host"]
    if args.source.stat().st_size > 8_000_000:
        raise ValueError("Legacy configuration too large")
    legacy = load(args.source, {})
    if not isinstance(legacy, dict) or set(legacy) - {"defaults", "overrides"}:
        raise ValueError("Expected UGUI defaults and overrides only")
    defaults = legacy.get("defaults", {})
    overrides = legacy.get("overrides", {})
    if (
        not isinstance(defaults, dict)
        or not isinstance(overrides, dict)
        or not isinstance(overrides.get(host, {}), dict)
    ):
        raise ValueError("Invalid UGUI override object")
    options = defaults | overrides.get(host, {})
    data, manual = translate(options)
    reference = list(map(int, config.get("reference", "1125x2436").split("x")))
    if "fillRoot" in options and options["fillRoot"] != case.get("fillRoot", True):
        manual.append("fillRoot")
    if options.get("reference", reference) not in (reference, [0, 0]):
        manual.append("reference")
    preview = Preview(root, root / host)
    preview.configure(data)
    for size in config["sizes"]:
        width, height = map(int, size.split("x"))
        device = device_for(config, width, height)
        if options.get("match", 0) != device.get("match", 0) and "match" not in manual:
            manual.append("match")
        preview.draw(
            width,
            height,
            case.get("fillRoot", True),
            reference,
            device=device,
            geometry_only=True,
        )
    if args.apply:
        if manual:
            raise ValueError(
                "Resolve incompatible options before applying: " + ",".join(manual)
            )
        project = ProjectRules(root)
        if args.name in load(project.home / "recipes.json", {}):
            raise ValueError("Choose a new private recipe name")
        store_recipe(root, args.name, dict(host=host, data=data))
    return dict(
        recipe=args.name,
        applied=args.apply,
        nodes=len(data["nodes"]),
        sizes=len(config["sizes"]),
        manualReview=manual,
        compatible=not manual,
    )
