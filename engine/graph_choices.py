"""Deterministic graph shape analysis and choice matching module for math problems.

This module computes geometric/qualitative graph shapes (start sign, end vs start,
monotonicity, concavity) of a function over an interval [a, b] purely via symbolic
and deterministic numerical calculus without visual inspection.

Complexity limits:
- Expression length is bounded by open_math.MAX_CHARS (800 chars) in parse_statement.
- Sampling evaluation is strictly bounded to 400 uniform internal points in (a, b)
  evaluated via sympy lambdify ("math", "sympy") or subs().evalf().
- Any complex, NaN, or non-finite values encountered raise ValueError.
"""
from __future__ import annotations

import math
from typing import Any, Literal, TypedDict

import sympy as sp
from open_math import parse_statement

GraphShape = TypedDict(
    "GraphShape",
    {
        "start": Literal["negative", "zero", "positive"],  # 왼쪽 끝 값의 부호
        "end_vs_start": Literal["lower", "equal", "higher"],
        "monotonic": Literal["increasing", "decreasing", "none"],  # 열린 구간에서 엄밀
        "concavity": list[Literal["up", "down", "line"]],  # 왼쪽에서 오른쪽 조각 순서, 같은 값 병합
    },
)

NUM_SAMPLES = 400


def _eval_endpoint_value(expr: Any, x: Any, pt_expr: Any, direction: str | None = None) -> Any:
    """Evaluate expression at an endpoint; falls back to limit if undefined."""
    val = None
    try:
        cand = expr.subs(x, pt_expr)
        if not (cand.has(sp.nan, sp.zoo, sp.oo, -sp.oo) or cand.is_infinite):
            cand_eval = cand.evalf()
            if not (cand_eval.has(sp.nan, sp.zoo, sp.oo, -sp.oo) or cand_eval.is_infinite):
                val = cand
    except Exception:  # noqa: BLE001 - sympy subs/evalf can raise various evaluation errors
        val = None

    if val is None and direction is not None:
        try:
            lim = sp.limit(expr, x, pt_expr, dir=direction)
            if not (lim.has(sp.nan, sp.zoo, sp.oo, -sp.oo) or lim.is_infinite):
                val = lim
        except Exception:  # noqa: BLE001 - sympy limit can raise various evaluation errors
            val = None

    if val is None:
        raise ValueError(f"Function undefined at endpoint {pt_expr}")

    return val


def _sign_of(val: Any) -> Literal["negative", "zero", "positive"]:
    """Determine sign as negative, zero, or positive (exact first, then 1e-9 tolerance)."""
    if (hasattr(val, "is_real") and val.is_real is False) or val.has(sp.I):
        raise ValueError("Complex value encountered")

    if val.is_zero is True:
        return "zero"
    if val.is_positive is True:
        return "positive"
    if val.is_negative is True:
        return "negative"

    try:
        val_eval = val.evalf()
        c = complex(val_eval)
        if abs(c.imag) > 1e-11:
            raise ValueError("Complex value encountered")
        val_f = c.real
    except Exception as e:
        if isinstance(e, ValueError) and "Complex" in str(e):
            raise
        raise ValueError(f"Cannot evaluate value to real float: {val}") from e

    if math.isnan(val_f) or math.isinf(val_f):
        raise ValueError("Non-finite value encountered")

    if abs(val_f) < 1e-9:
        return "zero"
    return "positive" if val_f > 0 else "negative"


def _compare_end_vs_start(vb: Any, va: Any) -> Literal["lower", "equal", "higher"]:
    """Compare b vs a endpoint values (exact first, then 1e-9 tolerance)."""
    diff = vb - va
    if (hasattr(diff, "is_real") and diff.is_real is False) or diff.has(sp.I):
        raise ValueError("Complex value encountered")

    if diff.is_zero is True:
        return "equal"
    if diff.is_positive is True:
        return "higher"
    if diff.is_negative is True:
        return "lower"

    try:
        diff_eval = diff.evalf()
        c = complex(diff_eval)
        if abs(c.imag) > 1e-11:
            raise ValueError("Complex value encountered")
        diff_f = c.real
    except Exception as e:
        if isinstance(e, ValueError) and "Complex" in str(e):
            raise
        raise ValueError(f"Cannot evaluate difference to real float: {diff}") from e

    if math.isnan(diff_f) or math.isinf(diff_f):
        raise ValueError("Non-finite difference encountered")

    if abs(diff_f) < 1e-9:
        return "equal"
    return "higher" if diff_f > 0 else "lower"


def _eval_on_samples(expr: Any, x: Any, samples: list[float]) -> list[float]:
    """Evaluate expression on numerical samples; bounded workload."""
    if expr.is_number:
        val_eval = expr.evalf()
        if not val_eval.is_real or val_eval.has(sp.I):
            raise ValueError(f"Complex value in expression: {expr}")
        val_f = float(val_eval)
        if math.isnan(val_f) or math.isinf(val_f):
            raise ValueError(f"Non-finite value in expression: {expr}")
        return [val_f] * len(samples)

    try:
        fn = sp.lambdify(x, expr, modules=["math", "sympy"])
        vals: list[float] = []
        for s in samples:
            res = fn(s)
            if isinstance(res, complex):
                if abs(res.imag) > 1e-11:
                    raise ValueError(f"Complex value encountered in evaluation: {res}")
                res = res.real
            elif hasattr(res, "has") and res.has(sp.I):
                raise ValueError(f"Complex value encountered in evaluation: {res}")
            res_f = float(res)
            if math.isnan(res_f) or math.isinf(res_f):
                raise ValueError(f"Non-finite value encountered in evaluation: {res_f}")
            vals.append(res_f)
        return vals
    except (ValueError, TypeError, ZeroDivisionError, OverflowError, NameError) as exc:
        if isinstance(exc, ValueError) and ("Complex" in str(exc) or "Non-finite" in str(exc)):
            raise
        try:
            vals = []
            for s in samples:
                res = expr.subs(x, s).evalf()
                if not res.is_real or res.has(sp.I):
                    raise ValueError(f"Complex value encountered in evaluation: {res}")
                res_f = float(res)
                if math.isnan(res_f) or math.isinf(res_f):
                    raise ValueError(f"Non-finite value encountered in evaluation: {res_f}")
                vals.append(res_f)
            return vals
        except Exception as e:
            raise ValueError(f"Failed to evaluate expression on samples: {e}") from e


def _process_concavity_runs(raw_signs: list[str]) -> list[Literal["up", "down", "line"]]:
    """Process raw signs into merged concavity segments handling noise and inflection points."""
    runs: list[list[Any]] = []
    for s in raw_signs:
        if runs and runs[-1][0] == s:
            runs[-1][1] += 1
        else:
            runs.append([s, 1])

    changed = True
    while changed and len(runs) > 1:
        changed = False

        # 1. Flip noise: length-1 segment between identical signs (e.g. up, down(1), up -> up)
        for i in range(1, len(runs) - 1):
            if runs[i][1] == 1 and runs[i - 1][0] == runs[i + 1][0]:
                runs[i - 1][1] += 1 + runs[i + 1][1]
                del runs[i : i + 2]
                changed = True
                break
        if changed:
            continue

        # 2. Inflection point: isolated 0 (line with length 1) absorbed by neighbor
        for i in range(len(runs)):
            if runs[i][0] == "line" and runs[i][1] == 1:
                if i > 0:
                    runs[i - 1][1] += 1
                    del runs[i]
                elif i < len(runs) - 1:
                    runs[i + 1][1] += 1
                    del runs[i]
                changed = True
                break
        if changed:
            merged: list[list[Any]] = []
            for r in runs:
                if merged and merged[-1][0] == r[0]:
                    merged[-1][1] += r[1]
                else:
                    merged.append(r)
            runs = merged
            continue

        # 3. Any other isolated length-1 segment: absorb into larger neighbor
        for i in range(len(runs)):
            if runs[i][1] == 1:
                if 0 < i < len(runs) - 1:
                    if runs[i - 1][1] >= runs[i + 1][1]:
                        runs[i - 1][1] += 1
                    else:
                        runs[i + 1][1] += 1
                    del runs[i]
                elif i == 0 and len(runs) > 1:
                    runs[1][1] += 1
                    del runs[0]
                elif i == len(runs) - 1 and len(runs) > 1:
                    runs[i - 1][1] += 1
                    del runs[i]
                changed = True
                break
        if changed:
            merged = []
            for r in runs:
                if merged and merged[-1][0] == r[0]:
                    merged[-1][1] += r[1]
                else:
                    merged.append(r)
            runs = merged

    # Merge consecutive identical values
    final_signs: list[Literal["up", "down", "line"]] = []
    for r in runs:
        if not final_signs or final_signs[-1] != r[0]:
            final_signs.append(r[0])
    return final_signs


def shape_of(expr: str, var: str, a: str, b: str) -> GraphShape:
    """Compute the deterministic geometric graph shape of expr on [a, b]."""
    # 1. Parse expr, a, b via open_math.parse_statement; let MathSyntaxError propagate
    f_expr = parse_statement(expr).clauses[0].operands[0]
    a_expr = parse_statement(a).clauses[0].operands[0]
    b_expr = parse_statement(b).clauses[0].operands[0]

    # 2. Check variable matching and ensure no other free symbols in expr
    var_symbols = [s for s in f_expr.free_symbols if s.name == var]
    other_symbols = [s for s in f_expr.free_symbols if s.name != var]
    if other_symbols:
        raise ValueError(f"Expression contains free symbols other than '{var}': {other_symbols}")

    x = var_symbols[0] if var_symbols else sp.Symbol(var)

    # Endpoints must not contain free symbols
    if a_expr.free_symbols:
        raise ValueError(f"Endpoint 'a' contains free symbols: {a_expr.free_symbols}")
    if b_expr.free_symbols:
        raise ValueError(f"Endpoint 'b' contains free symbols: {b_expr.free_symbols}")

    # 3. Numeric interval check
    a_eval = a_expr.evalf()
    b_eval = b_expr.evalf()
    if not a_eval.is_real or a_eval.has(sp.I) or not b_eval.is_real or b_eval.has(sp.I):
        raise ValueError("Endpoints must be real numbers")

    a_val = float(a_eval)
    b_val = float(b_eval)
    if math.isnan(a_val) or math.isinf(a_val) or math.isnan(b_val) or math.isinf(b_val):
        raise ValueError("Endpoints must be finite real numbers")
    if a_val >= b_val:
        raise ValueError(f"Invalid interval: [{a_val}, {b_val}] (requires a < b)")

    # 4. Start sign (a, or right limit if undefined)
    va = _eval_endpoint_value(f_expr, x, a_expr, direction="+")
    start_sign = _sign_of(va)

    # 5. end_vs_start (b vs a; b uses left limit if undefined)
    vb = _eval_endpoint_value(f_expr, x, b_expr, direction="-")
    end_vs_start = _compare_end_vs_start(vb, va)

    # 6. Sampling inside open interval (a, b)
    h = (b_val - a_val) / NUM_SAMPLES
    samples = [a_val + (i + 0.5) * h for i in range(NUM_SAMPLES)]

    f_prime = sp.diff(f_expr, x)
    f_double_prime = sp.diff(f_prime, x)

    # 7. Monotonicity on 400 uniform internal samples of f'
    d_vals = _eval_on_samples(f_prime, x, samples)
    all_ge_neg_eps = all(d >= -1e-12 for d in d_vals)
    any_gt_eps = any(d > 1e-12 for d in d_vals)

    all_le_pos_eps = all(d <= 1e-12 for d in d_vals)
    any_lt_neg_eps = any(d < -1e-12 for d in d_vals)

    if all_ge_neg_eps and any_gt_eps:
        monotonic = "increasing"
    elif all_le_pos_eps and any_lt_neg_eps:
        monotonic = "decreasing"
    else:
        monotonic = "none"

    # 8. Concavity on internal samples of f''
    dd_vals = _eval_on_samples(f_double_prime, x, samples)
    raw_signs = []
    for v in dd_vals:
        if abs(v) < 1e-9:
            raw_signs.append("line")
        elif v > 0:
            raw_signs.append("up")
        else:
            raw_signs.append("down")

    if all(s == "line" for s in raw_signs):
        concavity: list[Literal["up", "down", "line"]] = ["line"]
    else:
        concavity = _process_concavity_runs(raw_signs)

    return {
        "start": start_sign,
        "end_vs_start": end_vs_start,
        "monotonic": monotonic,
        "concavity": concavity,
    }


def match_choice(shape: GraphShape, choices: list[GraphShape]) -> int | None:
    """Return choice index if exactly one matches all four properties, else None."""
    matched = [
        i
        for i, c in enumerate(choices)
        if c.get("start") == shape.get("start")
        and c.get("end_vs_start") == shape.get("end_vs_start")
        and c.get("monotonic") == shape.get("monotonic")
        and c.get("concavity") == shape.get("concavity")
    ]
    if len(matched) == 1:
        return matched[0]
    return None


SHAPE_VALUES = {
    "start": ("negative", "zero", "positive"),
    "end_vs_start": ("lower", "equal", "higher"),
    "monotonic": ("increasing", "decreasing", "none"),
}
CONCAVITY_VALUES = ("up", "down", "line")
GRAPH_CHOICE_TASK = (
    "This problem asks which graph is right. Solve for the function of {var} whose graph is drawn for "
    "{start} <= {var} <= {end}, and make final_answer that function's expression in the grammar (for example "
    "5-4*cos(theta)), never a choice label or number; the choice is picked by computing the graph's shape.")


def read_graph_choice(spec: Any) -> dict:
    """The teacher-confirmed graph choice task: {var, from, to, choices: [{label, start, end_vs_start, monotonic,
    concavity}]}. Anything else is rejected, so a half-read figure never reaches the answer."""
    if not isinstance(spec, dict) or not all(isinstance(spec.get(k), str) and spec[k].strip() for k in ("var", "from", "to")):
        raise ValueError("Graph choice needs var, from and to")
    choices = spec.get("choices")
    if not isinstance(choices, list) or not 2 <= len(choices) <= 5:
        raise ValueError("Graph choice needs two to five choices")
    read = []
    for choice in choices:
        if not isinstance(choice, dict) or not isinstance(choice.get("label"), str) or not choice["label"].strip():
            raise ValueError("Each graph choice needs a label")
        if any(choice.get(k) not in values for k, values in SHAPE_VALUES.items()):
            raise ValueError(f"Graph choice {choice['label']} has an unknown shape value")
        concavity = choice.get("concavity")
        if not isinstance(concavity, list) or not 1 <= len(concavity) <= 4 or any(c not in CONCAVITY_VALUES for c in concavity):
            raise ValueError(f"Graph choice {choice['label']} has an unknown concavity")
        read.append({"label": choice["label"].strip(), **{k: choice[k] for k in SHAPE_VALUES}, "concavity": list(concavity)})
    return {"var": spec["var"].strip(), "from": spec["from"].strip(), "to": spec["to"].strip(), "choices": read}


def resolve_graph_choice(spec: dict, function: str) -> dict | None:
    """The one choice whose confirmed shape equals the computed shape of function, or None when no single choice
    matches or the function cannot be analysed (the explanation is then not released)."""
    try:
        shape = shape_of(function, spec["var"], spec["from"], spec["to"])
    except Exception:  # noqa: BLE001 - a syntax error, a complex value or a SymPy failure all mean "not analysable"
        return None
    index = match_choice(shape, [{k: c[k] for k in ("start", "end_vs_start", "monotonic", "concavity")}
                                 for c in spec["choices"]])
    if index is None:
        return None
    return {"index": index, "label": spec["choices"][index]["label"], "function": function, "shape": dict(shape)}
