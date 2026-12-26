"""Opt-in, local replay of a bounded allowlist of component state."""

from base64 import b64decode
from hashlib import sha256
import math
import re

from offline_overrides import FIELDS, PROPERTIES, validate_property
from project_rules import ProjectRules, load, save


def _number(value):
    if type(value) not in (int, float) or not math.isfinite(value) or abs(value) > 1e7:
        raise ValueError("Expected bounded numeric state")
    return value


def _copy_field(field, value, nodes, rect):
    if field in FIELDS or field == "scroll":
        if not isinstance(value, list) or len(value) != (3 if field == "scale" else 2):
            raise ValueError("Invalid state vector")
        parts = list(map(_number, value))
        if field == "scroll" and not all(0 <= v <= 1 for v in parts):
            raise ValueError("Invalid scrolling value")
        (nodes if field == "scroll" else rect)[field] = parts
    elif field in PROPERTIES:
        validate_property(field, value)
        nodes[field] = value
    elif field in ("groupAlpha", "value"):
        nodes[field] = _number(value)
        if field == "groupAlpha" and not 0 <= value <= 1:
            raise ValueError("Invalid group opacity")
    elif field in ("isOn", "ignoreParentGroups"):
        if type(value) is not bool:
            raise ValueError("Expected boolean state")
        nodes[field] = value
    elif field == "textLength":
        if type(value) is not int or not 0 <= value <= 2048:
            raise ValueError("Invalid redacted length")
        nodes["text"] = "x" * value
    else:
        raise ValueError("State property is not on the replay allowlist")


def sanitize(properties, selection, encoding=None):
    """Selection maps source labels to reviewed targets, never copying source strings."""
    if not isinstance(properties, list) or len(properties) > 50000:
        raise ValueError("Expected a bounded properties array")
    if not isinstance(selection, dict) or not 1 <= len(selection) <= 500:
        raise ValueError("Provide a non-empty snapshot map with up to 500 entries")
    if encoding not in (None, "plain", "base64"):
        raise ValueError("Unknown snapshot path encoding")
    records = {}
    for record in properties:
        if not isinstance(record, dict) or not isinstance(record.get("path"), str):
            raise ValueError("Invalid component sample")
        key = record["path"]
        if encoding == "base64":
            try:
                key = b64decode(key, validate=True).decode("utf-8")
            except (ValueError, UnicodeError) as exc:
                raise ValueError("Invalid encoded snapshot path") from exc
        if key in selection:
            if key in records:
                raise ValueError("Ambiguous source path in component sample")
            records[key] = record
    data = dict(nodes={}, overrides=[])
    fields = 0
    seen = set()
    for key, rule in selection.items():
        if (
            not isinstance(rule, dict)
            or set(rule) != {"target", "fields"}
            or key not in records
        ):
            raise ValueError("Missing component or invalid snapshot map")
        target = rule["target"]
        requested = rule["fields"]
        if (
            not isinstance(target, str)
            or not target
            or len(target) > 512
            or target in seen
            or not isinstance(requested, list)
            or not 1 <= len(requested) <= 24
        ):
            raise ValueError("Expected unique target and explicit field list")
        seen.add(target)
        node, rect = {}, {}
        for field in requested:
            if not isinstance(field, str) or field not in records[key]:
                raise ValueError("Selected state field unavailable")
            _copy_field(field, records[key][field], node, rect)
            fields += 1
        if node:
            data["nodes"][target] = node
        if rect:
            data["overrides"].append(dict(path=target, **rect))
    return data, fields


def _location(root, name):
    if not isinstance(name, str) or not re.fullmatch(r"[\w-]{1,80}", name):
        raise ValueError("Invalid private snapshot name")
    project = ProjectRules(root)
    location = (
        project.home / "snapshots" / (sha256(name.encode()).hexdigest() + ".json")
    )
    if location.resolve().is_relative_to(
        project.root
    ) or not location.resolve().is_relative_to(project.home.resolve()):
        raise ValueError("Keep private snapshots outside project assets")
    return location


def replay(root, case):
    if not root:
        raise ValueError("A project is required for a private snapshot")
    item = load(_location(root, case["runtimeSnapshot"]), {})
    if item.get("version") != 1 or item.get("host") != case["host"]:
        raise ValueError("Missing snapshot or mismatched host")
    return item["data"]


def run(args, root, config):
    from atlas_scenarios import merge_state
    from offline_ui import Preview

    cases = [case for case in config["cases"] if case["id"] == args.case]
    if len(cases) != 1:
        raise ValueError("Select exactly one snapshot case")
    case = cases[0]
    target = _location(root, args.name)
    if args.source.stat().st_size > 32_000_000 or args.map.stat().st_size > 1_000_000:
        raise ValueError("Snapshot source or map exceeds budget")
    source = load(args.source, {})
    if not isinstance(source, dict):
        raise ValueError("Expected JSON component snapshot")
    selection = load(args.map, {})
    data, count = sanitize(source.get("properties"), selection, source.get("encoding"))
    preview = Preview(root, root / case["host"])
    preview.configure(merge_state(case.get("data", {}), data))
    w, h = map(int, config["sizes"][0].split("x"))
    preview.draw(w, h, geometry_only=True)
    record = dict(version=1, host=case["host"], data=data)
    if args.apply:
        if target.exists() and load(target, {}) != record:
            raise ValueError("Choose a new snapshot name")
        save(target, record)
    return dict(
        stored=args.apply,
        components=len(selection),
        fields=count,
        text="length-only",
        runtimeSnapshot=args.name,
    )
