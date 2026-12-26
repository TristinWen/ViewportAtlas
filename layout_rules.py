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


def number(expr, ctx, depth=0):
    if depth > 40:
        raise ValueError("Layout expression depth exceeded")

    def recurse(value):
        return number(value, ctx, depth + 1)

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
            return recurse(args[1] if recurse(args[0]) else args[2])
        if not isinstance(op, str) or op not in OPS or len(args) != 2:
            raise ValueError("Invalid numeric operation")
        try:
            value = OPS[op](recurse(args[0]), recurse(args[1]))
        except (ArithmeticError, TypeError) as exc:
            raise ValueError("Invalid layout arithmetic: " + op) from exc
    else:
        value = expr
    if (
        type(value) not in (float, int, bool)
        or not -1e12 <= value <= 1e12
        or not math.isfinite(value)
    ):
        raise ValueError("Expected finite numeric layout value")
    return value


def apply(bindings, rect, screen, parent, scale, box=None, trace=None):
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
    budget = 4096
    written = set()
    for component, rule in bindings:
        ctx["component"] = component
        for step_index, step in enumerate(rule["steps"]):
            if step.get("phase", "before") != phase:
                continue
            items = component[step["each"]] if "each" in step else [{}]
            if not isinstance(items, list):
                raise ValueError("Expected serialized array")
            budget -= len(items)
            if budget < 0:
                raise ValueError("Layout rule iteration limit exceeded")
            for item_index, item in enumerate(items):
                ctx.update(item=item, rect=result, variables={})
                matched = bool(number(step.get("when", 1), ctx))
                if trace is not None:
                    event = dict(
                        source=rule.get("source"),
                        order=len(trace),
                        step=step_index,
                        item=item_index,
                        phase=phase,
                        matched=matched,
                        condition=step.get("when", 1),
                        parent=ctx["parent"],
                        screen=ctx["screen"],
                    )
                    trace.append(event)
                if not matched:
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
                if trace is not None:
                    event.update(
                        before={k: result.get(k) for k in patch},
                        set=patch,
                        variables=ctx["variables"],
                        conflicts=sorted(written.intersection(patch)),
                    )
                    written.update(patch)
                result = result | patch
    return result
