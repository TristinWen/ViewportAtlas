"""Small, data-only expression language for reviewed layout policies."""

import math, operator
from offline_overrides import FIELDS

OPS = {
    "+": operator.add,
    "-": operator.sub,
    "*": operator.mul,
    "/": operator.truediv,
    "min": min,
    "max": max,
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "==": operator.eq,
    "&": operator.and_,
}


def number(expr, ctx):
    if isinstance(expr, str):
        parts = expr.split(".")
        value = ctx
        for part in parts:
            if not isinstance(value, dict) or part not in value:
                raise ValueError("Unknown layout field " + expr)
            value = value[part]
    elif isinstance(expr, list) and expr:
        op, *args = expr
        if op == "if" and len(args) == 3:
            return number(args[1] if number(args[0], ctx) else args[2], ctx)
        if op not in OPS or len(args) != 2:
            raise ValueError("Invalid numeric operation")
        value = OPS[op](number(args[0], ctx), number(args[1], ctx))
    else:
        value = expr
    if (
        type(value) not in (float, int, bool)
        or not -1e12 <= value <= 1e12
        or not math.isfinite(value)
    ):
        raise ValueError("Expected finite numeric layout value")
    return value


def apply(bindings, rect, screen, parent, scale, box=None):
    if not bindings:
        return rect
    phase = "before" if box is None else "after"
    result = rect
    ctx = dict(
        screen=dict(w=screen[0], h=screen[1]),
        parent=dict(w=parent[2] / scale, h=parent[3] / scale),
    )
    if box is not None:
        ctx["size"] = dict(w=box[2] / scale, h=box[3] / scale)
    for component, rule in bindings:
        ctx["component"] = component
        for step in rule["steps"]:
            if step.get("phase", "before") != phase:
                continue
            items = component[step["each"]] if "each" in step else [{}]
            if not isinstance(items, list):
                raise ValueError("Expected serialized array")
            for item in items:
                ctx.update(item=item, rect=result, variables={})
                if not number(step.get("when", 1), ctx):
                    continue
                for k, expr in step.get("let", {}).items():
                    ctx["variables"][k] = number(expr, ctx)
                patch = {}
                for field, vector in step["set"].items():
                    if field not in FIELDS or phase == "after" and field != "scale":
                        raise ValueError("Invalid field for layout phase: " + field)
                    if not isinstance(vector, list) or len(vector) != (
                        3 if field == "scale" else 2
                    ):
                        raise ValueError("Invalid layout vector")
                    patch[FIELDS[field]] = {
                        k: number(expr, ctx) for k, expr in zip("xyz", vector)
                    }
                result = result | patch
    return result
