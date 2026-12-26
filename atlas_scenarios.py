"""Bounded data-only scene recipes, compiled once before backend selection."""

import json
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from itertools import product
from math import prod
from pathlib import Path

from composition_plan import capabilities
from project_rules import ProjectRules, digest, load, save

TOKEN = re.compile(r"\$\{([\w.-]+)\}")
RECIPE = re.compile(r"^[\w-]{1,80}$")


def _get(scope, field):
    item = scope
    for segment in field.split("."):
        if isinstance(item, dict) and segment in item:
            item = item[segment]
        elif isinstance(item, list) and segment.isdigit() and int(segment) < len(item):
            item = item[int(segment)]
        else:
            raise ValueError("Unbound recipe field: " + field)
    return item


def _merge(left, right):
    out = dict(left)
    for k, v in right.items():
        out[k] = (
            _merge(out[k], v)
            if isinstance(v, dict) and isinstance(out.get(k), dict)
            else v
        )
    return out


def _pseudo(text, mode):
    if not mode:
        return text
    if mode == "long":
        return "［" + text + " " + "W" * max(8, len(text) // 2) + "］"
    if mode == "digits":
        return re.sub(r"[0-9]+", lambda m: m[0] + "000", text)
    if mode == "mirror":
        return "\u2067" + text[::-1] + "\u2069"
    if mode == "punctuation":
        return "「" + text + "，。！？）」"
    raise ValueError("Unknown pseudo locale")


def _format(number, kind, spec, scope):
    if kind in {"date", "time", "datetime"}:
        offset = spec.get("offsetMinutes", 0)
        if type(offset) is not int or abs(offset) > 14 * 60:
            raise ValueError("Invalid time offset")
        try:
            dt = datetime.fromtimestamp(
                float(number), timezone(timedelta(minutes=offset))
            )
        except (OverflowError, OSError, ValueError) as exc:
            raise ValueError("Invalid timestamp") from exc
        return dt.strftime(
            dict(date="%Y-%m-%d", time="%H:%M:%S", datetime="%Y-%m-%d %H:%M:%S")[kind]
        )
    if kind not in ("number", "money", "percent"):
        raise ValueError("Unsupported recipe format")
    places = spec.get("places", 2 if kind == "money" else 0)
    if type(places) is not int or not 0 <= places <= 8:
        raise ValueError("Invalid decimal places")
    try:
        amount = Decimal(str(number))
    except InvalidOperation as exc:
        raise ValueError("Expected decimal number") from exc
    if not amount.is_finite() or abs(amount.adjusted()) > 32:
        raise ValueError("Invalid recipe number")
    if kind == "percent":
        amount *= 100
    value = format(amount, f",.{places}f")
    if scope["locale"].split("-")[0] in {"de", "es", "fr"}:
        value = value.translate(
            str.maketrans(
                {",": "\u202f" if scope["locale"].startswith("fr") else ".", ".": ","}
            )
        )
    return str(spec.get("symbol", "")) + value + ("%" if kind == "percent" else "")


def store_recipe(root, name, recipe):
    """Keep reviewed bindings and dependency fingerprints outside the Unity project."""
    if not RECIPE.fullmatch(name) or not isinstance(recipe, dict):
        raise ValueError("Invalid recipe")
    project = ProjectRules(root)
    file = project.home / "recipes.json"
    if file.resolve().is_relative_to(project.root):
        raise ValueError("Recipe store must be outside project")
    deps = {rel: digest(project.local(rel)) for rel in recipe.get("dependencies", [])}
    expected = recipe.get("dependencies")
    if isinstance(expected, dict) and expected != deps:
        raise ValueError("Source changed after binding review")
    recipes = load(file, {})
    recipes[name] = dict(recipe, dependencies=deps)
    save(file, recipes)
    return dict(recipe=name, dependencies=deps)


def binding_review(root, sources):
    """Surface creation, binding and visibility call sites without executing code."""
    project = ProjectRules(root)
    signals = re.compile(
        r"\b(?:Instantiate|SetActive|SetParent|SetText|Bind|Refresh|GetComponent|SetData|AddChild)\s*\(|\.(?:text|sprite|enabled|isOn|value|interactable)\s*="
    )
    result = {}
    for rel in sources:
        path = project.local(rel)
        blob = path.read_bytes()
        lines = blob.decode("utf-8-sig", errors="replace").splitlines()
        matches = [i for i, line in enumerate(lines, 1) if signals.search(line)]
        result[rel] = dict(
            hash=sha256(blob).hexdigest(),
            lines=matches[:100],
            omitted=max(0, len(matches) - 100),
        )
    return result


def _draft_lists(lines, model, definitions):
    """Recognize only single-level foreach bodies with one explicit Instantiate."""
    plans = []
    consumed = set()
    loop = re.compile(
        r"foreach\s*\(\s*\w+\s+(\w+)\s+in\s+"
        + re.escape(model)
        + r"(\.\w+(?:\.\w+)*)\s*\)\s*\{?"
    )
    create = re.compile(r"\w+\s+(\w+)\s*=\s*Instantiate\(\s*(\w+)\s*,\s*(\w+)\s*\)\s*;")
    for num, line in enumerate(lines):
        header = loop.fullmatch(line.strip())
        if not header:
            continue
        owner = header[1]
        start = num + 1
        if not line.rstrip().endswith("{"):
            if start >= len(lines) or lines[start].strip() != "{":
                continue
            start += 1
        if start >= len(lines):
            continue
        instance = create.fullmatch(lines[start].strip())
        if not instance or instance[2] not in definitions:
            continue
        spec = definitions[instance[2]]
        if spec.get("parent") != instance[3]:
            continue
        row = re.escape(instance[1])
        target = r"(\w+)"
        value = re.escape(owner) + r"(\.\w+(?:\.\w+)*)"
        assign = re.compile(
            row
            + r"\."
            + target
            + r"\.(text|isOn|interactable|value)\s*=\s*"
            + value
            + r"\s*;"
        )
        show = re.compile(
            row
            + r"\."
            + target
            + r"(?:\.gameObject)?\.(SetActive|SetText)\(\s*"
            + value
            + r"\s*\)\s*;"
        )
        nodes = {}
        for i in range(start + 1, min(len(lines), start + 100)):
            body = lines[i].strip()
            if not body or body.startswith("//"):
                continue
            if body == "}":
                if nodes:
                    key = spec.get("key", "")
                    if not isinstance(key, str) or not key.isidentifier():
                        raise ValueError("A list draft requires an explicit item key")
                    plans.append(
                        dict(
                            mount=spec["mount"],
                            prefab=spec["prefab"],
                            each="$" + "{model" + header[2] + "}",
                            key="$" + "{item." + key + "}",
                            nodes=nodes,
                        )
                    )
                    consumed.update(range(start + 1, i + 1))
                break
            match = assign.fullmatch(body) or show.fullmatch(body)
            if not match or match[1] not in spec["fields"]:
                break
            path = spec["fields"][match[1]]
            field = {"SetActive": "active", "SetText": "text"}.get(match[2], match[2])
            if field in nodes.setdefault(path, {}):
                break
            nodes[path][field] = "$" + "{item" + match[3] + "}"
    return plans, consumed


def pending_review(root, name, sources=()):
    """No source lines are revisited for still-pinned dependencies."""
    project = ProjectRules(root)
    recipe = load(project.home / "recipes.json", {}).get(name)
    if recipe is None:
        raise ValueError("Unknown private recipe")
    pins = recipe.get("dependencies", {})
    changed = []
    missing = []
    for rel in dict.fromkeys([*pins, *sources]):
        try:
            actual = digest(project.local(rel))
        except (OSError, ValueError):
            missing.append(rel)
            continue
        if pins.get(rel) != actual:
            changed.append(rel)
    return dict(
        current=not (missing or changed),
        missing=missing,
        review=binding_review(root, changed) if changed else {},
    )


def binding_draft(root, sources, fields, model="model", lists=None):
    """Suggest only direct assignments with an explicit component-to-node map."""
    if not isinstance(fields, dict) or not all(
        isinstance(v, str) and v for v in fields.values()
    ):
        raise ValueError("Expected component name to node path mapping")
    if not isinstance(model, str) or not model.isidentifier():
        raise ValueError("Expected one model variable")
    project = ProjectRules(root)
    source_index = binding_review(root, sources)
    member = re.escape(model) + r"((?:\.\w+)+)"
    direct = re.compile(
        r"(?:this\.)?(\w+)\.(text|isOn|value|interactable)\s*=\s*" + member + r"\s*;"
    )
    setter = re.compile(
        r"(?:this\.)?(\w+)(?:\.gameObject)?\.(SetActive|SetText)\(\s*"
        + member
        + r"\s*\)\s*;"
    )
    proposed, ambiguous, review = {}, {}, []
    composition = []
    for rel, record in source_index.items():
        if record["omitted"]:
            raise ValueError("Too many candidate lines for automatic draft: " + rel)
        blob = project.local(rel).read_bytes()
        if sha256(blob).hexdigest() != record["hash"]:
            raise ValueError("Source changed during binding review: " + rel)
        lines = blob.decode("utf-8-sig", errors="replace").splitlines()
        if lists:
            plans, consumed = _draft_lists(lines, model, lists)
            composition.extend(plans)
        else:
            consumed = set()
        for n in record["lines"]:
            if n in consumed:
                continue
            line = lines[n - 1].strip()
            match = direct.fullmatch(line) or setter.fullmatch(line)
            if not match or match[1] not in fields:
                review.append(dict(source=rel, line=n))
                continue
            field = {"SetActive": "active", "SetText": "text"}.get(match[2], match[2])
            key = fields[match[1]], field
            value = "$" + "{model" + match[3] + "}"
            if key in proposed and proposed[key] != value:
                ambiguous[key] = True
            if key in ambiguous:
                review.append(
                    dict(source=rel, line=n, reason="conflicting assignments")
                )
            proposed[key] = value
    nodes = {}
    for (path, field), value in proposed.items():
        if (path, field) not in ambiguous:
            nodes.setdefault(path, {})[field] = value
    return dict(
        recipe=dict(
            data=dict(
                nodes=nodes, **({"composition": composition} if composition else {})
            ),
            dependencies={k: v["hash"] for k, v in source_index.items()},
        ),
        review=review,
    )


def _recipe(config, case, root):
    spec = case.get("recipe", {})
    if isinstance(spec, str):
        name = spec
        spec = config.get("recipes", {}).get(name)
        if spec is None and root:
            spec = load(ProjectRules(root).home / "recipes.json", {}).get(name)
        if spec is None:
            raise ValueError("Unknown recipe: " + name)
    if not isinstance(spec, dict):
        raise ValueError("Expected recipe object")
    if "host" in spec and spec["host"] != case.get("host"):
        raise ValueError("Private recipe belongs to another host")
    deps = spec.get("dependencies", {})
    if deps:
        if not root or not isinstance(deps, dict):
            raise ValueError("Expected pinned recipe dependencies")
        project = ProjectRules(root)
        for rel, expected in deps.items():
            if digest(project.local(rel)) != expected:
                raise ValueError("Stale binding recipe: " + rel)
    return spec


class Compiler:
    def __init__(self, config, case, recipe, scope):
        self.scope = scope
        self.tables = config.get("translations", {})
        self.fallback = config.get("fallbackLocale", "en")
        self.pseudo = case.get("pseudo", recipe.get("pseudo"))
        self.audit = {"translations": {}, "lists": [], "warnings": []}
        self.remaining = 500
        self.tokens = 100000
        self.output = 0

    def bind(self, spec, scope, depth=0):
        self.tokens -= 1
        if self.tokens < 0 or depth > 64:
            raise ValueError("Recipe expression budget exceeded")

        def resolve(value):
            return self.bind(value, scope, depth + 1)

        if isinstance(spec, str):
            match = TOKEN.fullmatch(spec)
            if match:
                return _get(scope, match[1])

            def substitute(m):
                value = str(_get(scope, m[1]))
                self.output += len(value)
                if self.output > 4000000:
                    raise ValueError("Recipe text budget exceeded")
                return value

            return TOKEN.sub(substitute, spec)
        if isinstance(spec, list):
            return [resolve(v) for v in spec]
        if not isinstance(spec, dict):
            return spec
        if "$locale" in spec:
            key = str(resolve(spec["$locale"]))
            for locale in (scope["locale"], self.fallback):
                table = self.tables.get(locale, {})
                if key in table:
                    self.audit["translations"][key] = locale
                    return _pseudo(str(resolve(table[key])), self.pseudo)
            self.audit["warnings"].append("Missing translation: " + key)
            return spec.get("default", key)
        if "$format" in spec:
            return _format(resolve(spec["value"]), spec["$format"], spec, scope)
        if "$choose" in spec:
            options = spec["$choose"]
            if not isinstance(options, list) or not options:
                raise ValueError("Expected non-empty choice array")
            key = json.dumps(
                [scope["seed"], scope.get("lineage", []), spec.get("salt", "")],
                sort_keys=True,
            )
            return resolve(
                options[int(sha256(key.encode()).hexdigest()[:8], 16) % len(options)]
            )
        result = {}
        for key, value in spec.items():
            if key in ("composition", "children"):
                result[key] = self.mounts(value, scope, depth + 1)
            else:
                result[key] = resolve(value)
        return result

    def mounts(self, entries, scope, depth):
        if not isinstance(entries, list):
            raise ValueError("Expected composition array")
        result = []
        used = set()
        for entry in entries:
            if not isinstance(entry, dict):
                raise ValueError("Invalid composition entry")
            if "each" not in entry:
                self.remaining -= 1
                if self.remaining < 0:
                    raise ValueError("Recipe instance budget exceeded")
                result.append(self.bind(entry, scope, depth + 1))
                continue
            values = self.bind(entry["each"], scope, depth + 1)
            if not isinstance(values, list) or len(values) > 50000:
                raise ValueError("Expected bounded item list")
            if "sortBy" in entry:
                values = sorted(values, key=lambda row: _get(row, entry["sortBy"]))
            total = len(values)
            size = entry.get("poolSize", total)
            position = scope["position"]
            if type(size) is not int or size < 0:
                raise ValueError("Invalid poolSize")
            start = (
                max(0, total - size) * {"first": 0, "middle": 0.5, "last": 1}[position]
            )
            first = int(start)
            visible = range(first, min(first + size, total))
            self.remaining -= len(visible)
            if self.remaining < 0:
                raise ValueError("Recipe instance budget exceeded")
            self.audit["lists"].append(
                dict(
                    mount=entry["mount"],
                    total=total,
                    instantiated=len(visible),
                    indices=list(visible),
                    omitted=total - len(visible),
                )
            )
            template = {
                k: v
                for k, v in entry.items()
                if k not in ("each", "poolSize", "sortBy", "key")
            }
            for index, item in enumerate(values):
                local = dict(
                    scope, parent=scope.get("item", {}), item=item, index=index
                )
                key = self.bind(entry.get("key", "${index}"), local, depth + 1)
                if type(key) not in (str, int) or not str(key):
                    raise ValueError("Invalid item key")
                identity = (entry["mount"], key)
                if identity in used:
                    raise ValueError(
                        "Duplicate item key at " + entry["mount"] + ": " + str(key)
                    )
                used.add(identity)
                if index not in visible:
                    continue
                local.update(key=key, lineage=scope.get("lineage", []) + [key])
                result.append(dict(self.bind(template, local, depth + 1), key=key))
        return result


def _counts(matrix, model):
    counts = matrix.get("counts", [None])
    page = matrix.get("pageSize", 10)
    maximum = matrix.get("maxCount", len(model.get("items", [])))
    if type(page) is not int or type(maximum) is not int or page < 1 or maximum < 0:
        raise ValueError("Invalid page size or maximum")
    labels = {"empty": 0, "one": 1, "page": page, "overflow": page + 1, "max": maximum}
    values = []
    for count in counts:
        n = labels.get(count, count)
        if n is not None and (
            type(n) is not int or n < 0 or n > len(model.get("items", []))
        ):
            raise ValueError("Insufficient fixture rows for requested count")
        if n not in values:
            values.append(n)
    return values


def merge_state(data, state):
    """Layer known state over a scene without deleting its existing overrides."""
    original = data.get("nodes", {})
    values = {
        k: (v if isinstance(v, dict) else dict(text=v)) for k, v in original.items()
    }
    result = _merge(dict(data, nodes=values), state)
    if "overrides" in state:
        result["overrides"] = [*data.get("overrides", []), *state["overrides"]]
    return result


def expand_suite(config, root=None):
    """Expand each explicit state, locale and window once. Ordinary cases pass through."""
    cases = []
    root = Path(root).resolve() if root else None
    for case in config["cases"]:
        if not any(
            key in case
            for key in (
                "recipe",
                "matrix",
                "model",
                "sceneStack",
                "sceneFocus",
                "snapshot",
                "runtimeSnapshot",
                "pseudo",
                "keyframe",
            )
        ):
            cases.append(case)
            continue
        recipe = _recipe(config, case, root)
        matrix = case.get("matrix", {})
        model = _merge(recipe.get("model", {}), case.get("model", {}))
        states = matrix.get("states", [case.get("state", "default")])
        locales = matrix.get(
            "locales", [case.get("locale", config.get("fallbackLocale", "en"))]
        )
        positions = matrix.get("positions", ["first"])
        axes = (states, locales, positions, _counts(matrix, model))
        if (
            any(not isinstance(a, list) or not a for a in axes)
            or prod(map(len, axes)) + len(cases) > 4096
        ):
            raise ValueError("Invalid or excessive scenario matrix")
        for state, locale, position, count in product(*axes):
            if position not in ("first", "middle", "last") or not all(
                isinstance(v, str) and RECIPE.fullmatch(v) for v in (state, locale)
            ):
                raise ValueError("Invalid scenario label")
            local = dict(model)
            if count is not None:
                local["items"] = local["items"][:count]
            scope = dict(
                model=local,
                state=state,
                locale=locale,
                position=position,
                seed=case.get("seed", config.get("seed", 0)),
                now=case.get("now", config.get("now", 0)),
            )
            compiler = Compiler(config, case, recipe, scope)
            data = _merge(recipe.get("data", {}), case.get("data", {}))
            data = _merge(data, recipe.get("states", {}).get(state, {}))
            data = _merge(data, case.get("snapshot", {}))
            if "runtimeSnapshot" in case:
                from atlas_snapshot import replay

                data = merge_state(data, replay(root, case))
                compiler.audit["runtimeSnapshot"] = case["runtimeSnapshot"]
            frame = case.get("keyframe")
            if frame is not None:
                if frame in recipe.get("keyframes", {}):
                    data = _merge(data, recipe["keyframes"][frame])
                else:
                    compiler.audit["warnings"].append(
                        "Unknown static keyframe: " + str(frame)
                    )
            stack = case.get("sceneStack", [])
            result = compiler.bind(data, scope)
            if stack or "sceneFocus" in case:
                if not isinstance(stack, list) or len(stack) > 32:
                    raise ValueError("Expected at most 32 scene layers")
                layers = []
                mounts = result.setdefault("composition", [])
                for entry in stack:
                    if (
                        not isinstance(entry, dict)
                        or "each" in entry
                        or type(entry.get("modal", False)) is not bool
                    ):
                        raise ValueError("Expected one explicit scene layer per entry")
                    raw = {
                        k: v for k, v in entry.items() if k not in ("modal", "layer")
                    }
                    layer = compiler.mounts([raw], scope, 0)[0]
                    mount = layer["mount"]
                    slot = sum(m["mount"] == mount for m in mounts)
                    layers.append(
                        dict(
                            mount=mount,
                            slot=slot,
                            modal=entry.get("modal", False),
                            name=str(entry.get("layer", mount)),
                        )
                    )
                    mounts.append(layer)
                compiler.audit["sceneStack"] = [layer["mount"] for layer in layers]
                result["sceneContext"] = dict(
                    layers=layers, focus=case.get("sceneFocus")
                )
            name = case["id"]
            if matrix:
                name += "_" + "_".join(
                    str(v) for v in (state, locale, position, count) if v is not None
                )
            deps = list(
                dict.fromkeys(
                    [*case.get("dependencies", []), *recipe.get("dependencies", {})]
                )
            )
            row = {
                k: v
                for k, v in case.items()
                if k
                not in (
                    "recipe",
                    "matrix",
                    "model",
                    "snapshot",
                    "sceneStack",
                    "sceneFocus",
                )
            }
            row.pop("runtimeSnapshot", None)
            row.update(
                id=name,
                data=result,
                state=state,
                locale=locale,
                dependencies=deps,
                scenario=compiler.audit,
            )
            cases.append(row)
    if config.get("strictComparison"):
        for row in cases:
            capabilities(row.get("data", {}), strict=True)
    return dict(config, cases=cases)


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["review", "draft", "register"])
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--source", action="append")
    parser.add_argument(
        "--fields",
        type=Path,
        help="JSON map of component variable names to prefab paths",
    )
    parser.add_argument("--model", default="model")
    parser.add_argument(
        "--lists", type=Path, help="Reviewed Instantiate prefab and item field mapping"
    )
    parser.add_argument("--name")
    parser.add_argument("--file", type=Path, help="Reviewed JSON recipe, for register")
    args = parser.parse_args()
    if args.command == "register":
        if not args.name or not args.file or not args.file.is_file():
            parser.error("register requires --name and --file")
        content = load(args.file, {})
        result = store_recipe(args.root, args.name, content.get("recipe", content))
    elif args.command == "review" and args.name:
        result = pending_review(args.root, args.name, args.source or ())
    elif not args.source:
        parser.error("Expected one or more --source values")
    elif args.command == "review":
        result = binding_review(args.root, args.source)
    else:
        if not args.fields or not args.fields.is_file():
            parser.error("draft requires --fields with a JSON object")
        result = binding_draft(
            args.root,
            args.source,
            load(args.fields, {}),
            args.model,
            load(args.lists, {}) if args.lists else None,
        )
    print(json.dumps(result, separators=(",", ":"), ensure_ascii=True))


if __name__ == "__main__":
    main()
