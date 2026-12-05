"""Convert open math formula string to Typst math markup."""
from __future__ import annotations

import re
from typing import Any

import sympy as sp
from open_math import MathSyntaxError, parse_statement

_GREEK = {
    "alpha": "alpha",
    "beta": "beta",
    "gamma": "gamma",
    "theta": "theta",
    "phi": "phi",
    "omega": "omega",
    "lam": "lambda",
    "mu": "mu",
    "sigma": "sigma",
    "rho": "rho",
    "tau": "tau",
    "pi": "pi",
}
_RELOPS = {"=": "=", "!=": "!=", "<": "<", "<=": "<=", ">": ">", ">=": ">="}
_CONNECTORS = {
    "or": ' quad "또는" quad ',
    "and": ' quad "그리고" quad ',
    ",": ", ",
}


def _escape_str(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def _strip_negative(expr: Any) -> tuple[bool, Any]:
    if isinstance(expr, sp.Integer) and expr < 0:
        return True, sp.Integer(-expr)
    if isinstance(expr, sp.Float) and expr < 0:
        return True, sp.Float(-expr)
    if isinstance(expr, sp.Rational) and expr < 0:
        return True, sp.Rational(-expr.p, expr.q)
    if expr == -sp.oo:
        return True, sp.oo
    if isinstance(expr, (int, float)) and expr < 0:
        return True, -expr
    if isinstance(expr, sp.Mul):
        first = expr.args[0]
        if first == -1:
            return True, expr.args[1] if len(expr.args) == 2 else sp.Mul(*expr.args[1:], evaluate=False)
        if isinstance(first, (sp.Integer, sp.Float)) and first < 0:
            pos_first = -first
            if len(expr.args) == 2 and pos_first == 1:
                return True, expr.args[1]
            return True, sp.Mul(pos_first, *expr.args[1:], evaluate=False)
        if isinstance(first, sp.Rational) and first < 0:
            pos_first = sp.Rational(-first.p, first.q)
            return True, sp.Mul(pos_first, *expr.args[1:], evaluate=False)
    return False, expr


def _is_number_like(expr: Any) -> bool:
    if isinstance(expr, (sp.Integer, sp.Float, sp.Rational, int, float)):
        return True
    if isinstance(expr, sp.Pow):
        return _is_number_like(expr.args[0]) and _is_number_like(expr.args[1])
    return False


def _has_explicit_fraction_const(factors: list[Any]) -> bool:
    if any(isinstance(a, sp.Rational) and a.q != 1 for a in factors):
        return True
    if factors and isinstance(factors[0], sp.Pow):
        b, e = factors[0].args
        return bool((e == -1 or (isinstance(e, (sp.Integer, int)) and e < 0)) and _is_number_like(b))
    return False


def _starts_with_digit(expr: Any) -> bool:
    if isinstance(expr, (sp.Integer, sp.Float, sp.Rational, int, float)):
        return True
    if isinstance(expr, sp.Pow):
        b, e = expr.args
        if e == -1 or (isinstance(e, (sp.Integer, int)) and e < 0):
            return True
        if e == sp.Rational(1, 2):  # drawn as a radical sign: 2√5, never 2 · √5 (live run I, 2026-12-06)
            return False
        return False if _needs_brackets_in_pow(b) else _starts_with_digit(b)
    return False


def _ends_with_digit(expr: Any) -> bool:
    if isinstance(expr, (sp.Integer, sp.Float, int, float)):
        return True
    if isinstance(expr, sp.Rational):
        return expr.q == 1
    if isinstance(expr, sp.Pow):
        _b, e = expr.args
        return False if (e == -1 or (isinstance(e, (sp.Integer, int)) and e < 0)) else _ends_with_digit(e)
    return False


def _needs_brackets_in_pow(base: Any) -> bool:
    if isinstance(base, (sp.Add, sp.Mul, sp.Pow)):
        return True
    if _strip_negative(base)[0]:
        return True
    return bool(isinstance(base, sp.Rational) and base.q != 1)


def _split_fraction(expr: sp.Mul) -> tuple[list[Any], list[Any]]:
    num_args: list[Any] = []
    den_args: list[Any] = []
    for arg in expr.args:
        if isinstance(arg, sp.Pow):
            base, exp = arg.args
            if exp == -1:
                den_args.append(base)
                continue
            if isinstance(exp, (sp.Integer, int)) and exp < 0:
                den_args.append(sp.Pow(base, -exp, evaluate=False))
                continue
        if isinstance(arg, sp.Rational) and arg.q != 1:
            num_args.append(sp.Integer(arg.p))
            den_args.append(sp.Integer(arg.q))
            continue
        num_args.append(arg)
    return num_args, den_args


def _render_mul(expr: sp.Mul) -> str:
    is_neg, pos_first = _strip_negative(expr.args[0])
    pieces: list[str] = ["-"] if is_neg else []
    if is_neg:
        factors = list(expr.args[1:]) if pos_first == 1 and len(expr.args) > 1 else [pos_first] + list(expr.args[1:])
    else:
        factors = list(expr.args)

    if not _has_explicit_fraction_const(factors):
        num_args, den_args = _split_fraction(expr)
        if den_args:
            num_expr = (
                sp.Integer(1)
                if not num_args
                else num_args[0]
                if len(num_args) == 1
                else sp.Mul(*num_args, evaluate=False)
            )
            den_expr = den_args[0] if len(den_args) == 1 else sp.Mul(*den_args, evaluate=False)
            is_neg_f, pos_num = _strip_negative(num_expr)
            frac = f"frac({_expr_to_typst(pos_num)}, {_expr_to_typst(den_expr)})"
            return f"-{frac}" if is_neg_f else frac

    for i, factor in enumerate(factors):
        is_bracket = isinstance(factor, sp.Add) or (i > 0 and _strip_negative(factor)[0])
        if i > 0:
            has_dot = _ends_with_digit(factors[i - 1]) and _starts_with_digit(factor) and not is_bracket
            pieces.append(" dot " if has_dot else " ")
        pieces.append(f"lr(({_expr_to_typst(factor)}))" if is_bracket else _expr_to_typst(factor))
    return "".join(pieces)


def _render_add(expr: sp.Add) -> str:
    pieces: list[str] = []
    for i, term in enumerate(expr.args):
        is_neg, pos_term = _strip_negative(term)
        if i == 0:
            if is_neg:
                pieces.append("-")
        else:
            pieces.append("-" if is_neg else "+")
        pieces.append(_expr_to_typst(pos_term))
    return "".join(pieces)


def _render_pow(expr: sp.Pow) -> str:
    base, exp = expr.args
    if exp == sp.Rational(1, 2):
        return f"sqrt({_expr_to_typst(base)})"
    if isinstance(exp, sp.Rational) and exp.p == 1 and exp.q > 2:
        return f"root({exp.q}, {_expr_to_typst(base)})"
    if isinstance(exp, sp.Pow) and exp.args[1] == -1:
        deg_str = _expr_to_typst(exp.args[0])
        return f"root({deg_str}, {_expr_to_typst(base)})"
    if exp == -1:
        return f"frac(1, {_expr_to_typst(base)})"
    if isinstance(exp, (sp.Integer, int)) and exp < -1:
        pos_pow = sp.Pow(base, -exp, evaluate=False)
        return f"frac(1, {_expr_to_typst(pos_pow)})"
    base_str = f"lr(({_expr_to_typst(base)}))" if _needs_brackets_in_pow(base) else _expr_to_typst(base)
    exp_str = _expr_to_typst(exp)
    if len(exp_str) == 1 and exp_str.isalnum():
        return f"{base_str}^{exp_str}"
    return f"{base_str}^({exp_str})"


def _render_func(expr: sp.Function) -> str:
    cls_name = type(expr).__name__
    if cls_name == "KLog":
        x, b = expr.args[0], expr.args[1]
        return f"log_({_expr_to_typst(b)}) ({_expr_to_typst(x)})"
    if cls_name in ("KC", "KP", "KH"):
        sym = cls_name[1]
        n, k = expr.args[0], expr.args[1]
        args_str = f"{_expr_to_typst(n)}, {_expr_to_typst(k)}"
        return f'op("{sym}")({args_str})'
    if cls_name == "vec":  # vec(a), vec(AB) -> an arrowed vector
        argument = expr.args[0]
        letters = [str(arg) for arg in getattr(argument, "args", ())]
        inside = "".join(letters) if len(letters) == 2 and all(len(x) == 1 for x in letters) else _expr_to_typst(argument)
        return f"accent({inside}, arrow)"
    if cls_name == "dot":  # a written dot product, never a juxtaposition
        return " dot ".join(_expr_to_typst(arg) for arg in expr.args)
    args_str = ", ".join(_expr_to_typst(a) for a in expr.args)
    if cls_name == "KLn":
        return f"ln({args_str})"
    if cls_name == "exp":  # written e^x, as on screen
        return f"e^({args_str})"
    if cls_name in ("sin", "cos", "tan", "ln", "log"):
        return f"{cls_name}({args_str})"
    primed = re.fullmatch(r"([A-Za-z])_prime(\d)", cls_name)
    if primed:  # f'(x), g''(x): the grammar's derivative names
        return f"{primed.group(1)}{chr(39) * int(primed.group(2))}({args_str})"
    return f'op("{_escape_str(cls_name)}")({args_str})'


def _expr_to_typst(expr: Any) -> str:
    if isinstance(expr, (sp.Derivative, sp.Integral, sp.Limit, sp.Sum)):
        raise NotImplementedError("Calculus and sum nodes are not supported")
    if expr == sp.pi:
        return "pi"
    if expr == sp.E:
        return "e"
    if expr == sp.I:
        return "i"
    if expr == sp.oo:
        return "infinity"
    if expr == -sp.oo:
        return "-infinity"
    if isinstance(expr, sp.Symbol):
        if expr.name in _GREEK:
            return _GREEK[expr.name]
        if len(expr.name) == 1 or re.fullmatch(r"[A-Za-z]'+", expr.name):
            return expr.name  # F' is a primed letter in Typst math too
        if re.fullmatch(r"(?:[A-Z]'*){2}", expr.name):  # PF', A'B': one segment name, its letters spaced for Typst
            return " ".join(re.findall(r"[A-Z]'*", expr.name))
        return f'"{_escape_str(expr.name)}"'
    if isinstance(expr, sp.Integer):
        return str(expr)
    if isinstance(expr, sp.Float):
        return str(expr)
    if isinstance(expr, sp.Rational):
        if expr.q == 1:
            return str(expr.p)
        is_neg = expr.p < 0
        frac = f"frac({abs(expr.p)}, {expr.q})"
        return f"-{frac}" if is_neg else frac
    if isinstance(expr, (int, float)):
        return str(expr)
    if isinstance(expr, sp.Tuple):
        args_str = ", ".join(_expr_to_typst(arg) for arg in expr.args)
        return f"lr(({args_str}))"
    if isinstance(expr, sp.Abs):
        return f"abs({_expr_to_typst(expr.args[0])})"
    if isinstance(expr, sp.factorial):
        arg = expr.args[0]
        arg_str = f"lr(({_expr_to_typst(arg)}))" if isinstance(arg, (sp.Add, sp.Mul)) else _expr_to_typst(arg)
        return f"{arg_str}!"
    if isinstance(expr, sp.Pow):
        return _render_pow(expr)
    if isinstance(expr, sp.Mul):
        return _render_mul(expr)
    if isinstance(expr, sp.Add):
        return _render_add(expr)
    if isinstance(expr, sp.Function):
        return _render_func(expr)
    raise NotImplementedError(f"Unsupported node type: {type(expr)}")


def to_typst(text: str) -> str | None:
    """Convert open math formula string to Typst math markup without outer $ delimiters."""
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        statement = parse_statement(text, evaluate=False)
        clauses_str: list[str] = []
        for clause in statement.clauses:
            parts = [_expr_to_typst(clause.operands[0])]
            for op, operand in zip(clause.ops, clause.operands[1:]):
                sym = _RELOPS.get(op, op)
                parts.append(sym)
                parts.append(_expr_to_typst(operand))
            clauses_str.append("".join(parts))

        body = clauses_str[0]
        for conn, c_str in zip(statement.connectors, clauses_str[1:]):
            txt = _CONNECTORS.get(conn, f" {conn} ")
            body += txt + c_str
        return body
    except (MathSyntaxError, NotImplementedError):
        return None
