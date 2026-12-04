"""Convert open math formula string to Word OMML (<m:oMath>...</m:oMath>) XML."""
from __future__ import annotations

from typing import Any
from xml.sax.saxutils import escape

import sympy as sp
from open_math import MathSyntaxError, parse_statement

_GREEK = {
    "alpha": "α", "beta": "β", "gamma": "γ", "theta": "θ",
    "phi": "φ", "omega": "ω", "lam": "λ", "mu": "μ",
    "sigma": "σ", "rho": "ρ", "tau": "τ",
}
_RELOPS = {"=": "=", "!=": "≠", "<": "<", "<=": "≤", ">": ">", ">=": "≥"}
_CONNECTORS = {"or": " 또는 ", "and": " 그리고 ", ",": ", "}


def _r(text: str, plain: bool = False, preserve: bool = False) -> str:
    escaped = escape(text)
    space = ' xml:space="preserve"' if preserve else ""
    if plain:
        return f'<m:r><m:rPr><m:sty m:val="p"/></m:rPr><m:t{space}>{escaped}</m:t></m:r>'
    return f'<m:r><m:t{space}>{escaped}</m:t></m:r>'


def _d(inner: str, beg: str = "(", end: str = ")") -> str:
    if beg == "(" and end == ")":
        return f"<m:d><m:dPr/><m:e>{inner}</m:e></m:d>"
    return (
        f'<m:d><m:dPr><m:begChr m:val="{escape(beg)}"/><m:endChr m:val="{escape(end)}"/></m:dPr>'
        f"<m:e>{inner}</m:e></m:d>"
    )


def _strip_negative(expr: Any) -> tuple[bool, Any]:
    if isinstance(expr, sp.Integer) and expr < 0:
        return True, sp.Integer(-expr)
    if isinstance(expr, sp.Float) and expr < 0:
        return True, sp.Float(-expr)
    if isinstance(expr, sp.Rational) and expr < 0:
        return True, sp.Rational(-expr.p, expr.q)
    if expr == -sp.oo:
        return True, sp.oo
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
    pieces: list[str] = [_r("-", plain=True)] if is_neg else []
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
            frac = f"<m:f><m:num>{_expr_to_omml(pos_num)}</m:num><m:den>{_expr_to_omml(den_expr)}</m:den></m:f>"
            return f"{_r('-', plain=True)}{frac}" if is_neg_f else frac

    for i, factor in enumerate(factors):
        is_bracket = isinstance(factor, sp.Add) or (i > 0 and _strip_negative(factor)[0])
        if i > 0 and _ends_with_digit(factors[i - 1]) and _starts_with_digit(factor) and not is_bracket:
            pieces.append(_r("⋅", plain=True))
        pieces.append(_d(_expr_to_omml(factor)) if is_bracket else _expr_to_omml(factor))
    return "".join(pieces)


def _render_add(expr: sp.Add) -> str:
    pieces: list[str] = []
    for i, term in enumerate(expr.args):
        is_neg, pos_term = _strip_negative(term)
        if i == 0:
            if is_neg:
                pieces.append(_r("-", plain=True))
        else:
            pieces.append(_r("-" if is_neg else "+", plain=True))
        pieces.append(_expr_to_omml(pos_term))
    return "".join(pieces)


def _render_pow(expr: sp.Pow) -> str:
    base, exp = expr.args
    if exp == sp.Rational(1, 2):
        base_xml = _expr_to_omml(base)
        return f'<m:rad><m:radPr><m:degHide m:val="1"/></m:radPr><m:deg/><m:e>{base_xml}</m:e></m:rad>'
    if isinstance(exp, sp.Rational) and exp.p == 1 and exp.q > 2:
        deg_xml = _r(str(exp.q), plain=True)
        return f"<m:rad><m:deg>{deg_xml}</m:deg><m:e>{_expr_to_omml(base)}</m:e></m:rad>"
    if isinstance(exp, sp.Pow) and exp.args[1] == -1:
        deg_xml = _expr_to_omml(exp.args[0])
        return f"<m:rad><m:deg>{deg_xml}</m:deg><m:e>{_expr_to_omml(base)}</m:e></m:rad>"
    if exp == -1:
        return f"<m:f><m:num>{_r('1', plain=True)}</m:num><m:den>{_expr_to_omml(base)}</m:den></m:f>"
    if isinstance(exp, (sp.Integer, int)) and exp < -1:
        pos_pow = sp.Pow(base, -exp, evaluate=False)
        return f"<m:f><m:num>{_r('1', plain=True)}</m:num><m:den>{_expr_to_omml(pos_pow)}</m:den></m:f>"
    base_xml = _d(_expr_to_omml(base)) if _needs_brackets_in_pow(base) else _expr_to_omml(base)
    return f"<m:sSup><m:e>{base_xml}</m:e><m:sup>{_expr_to_omml(exp)}</m:sup></m:sSup>"


def _render_func(expr: sp.Function) -> str:
    cls_name = type(expr).__name__
    if cls_name == "KLog":
        x, b = expr.args[0], expr.args[1]
        fname = f"<m:sSub><m:e>{_r('log', plain=True)}</m:e><m:sub>{_expr_to_omml(b)}</m:sub></m:sSub>"
        return f"<m:func><m:fName>{fname}</m:fName><m:e>{_d(_expr_to_omml(x))}</m:e></m:func>"
    if cls_name in ("KC", "KP", "KH"):
        sym = cls_name[1]
        n, k = expr.args[0], expr.args[1]
        args_xml = f"{_expr_to_omml(n)}{_r(', ', plain=True, preserve=True)}{_expr_to_omml(k)}"
        return f"<m:func><m:fName>{_r(sym, plain=True)}</m:fName><m:e>{_d(args_xml)}</m:e></m:func>"
    if cls_name == "exp":  # written e^x, as on screen
        return f"<m:sSup><m:e>{_r('e', plain=True)}</m:e><m:sup>{_expr_to_omml(expr.args[0])}</m:sup></m:sSup>"
    fname_str = {"KLn": "ln", "log": "log"}.get(cls_name, cls_name)
    sep = _r(", ", plain=True, preserve=True)
    args_xml = sep.join(_expr_to_omml(a) for a in expr.args)
    return f"<m:func><m:fName>{_r(fname_str, plain=True)}</m:fName><m:e>{_d(args_xml)}</m:e></m:func>"


def _expr_to_omml(expr: Any) -> str:
    if isinstance(expr, (sp.Derivative, sp.Integral, sp.Limit, sp.Sum)):
        raise NotImplementedError("Calculus and sum nodes are not supported")
    if expr == sp.pi:
        return _r("π", plain=True)
    if expr == sp.E:
        return _r("e", plain=True)
    if expr == sp.I:
        return _r("i", plain=True)
    if expr == sp.oo:
        return _r("∞", plain=True)
    if expr == -sp.oo:
        return f"{_r('-', plain=True)}{_r('∞', plain=True)}"
    if isinstance(expr, sp.Symbol):
        return _r(_GREEK.get(expr.name, expr.name), plain=False)
    if isinstance(expr, sp.Integer):
        return _r(str(expr), plain=True)
    if isinstance(expr, sp.Float):
        return _r(str(expr), plain=True)
    if isinstance(expr, sp.Rational):
        if expr.q == 1:
            return _r(str(expr.p), plain=True)
        is_neg = expr.p < 0
        num_xml = _r(str(abs(expr.p)), plain=True)
        den_xml = _r(str(expr.q), plain=True)
        frac = f"<m:f><m:num>{num_xml}</m:num><m:den>{den_xml}</m:den></m:f>"
        return f"{_r('-', plain=True)}{frac}" if is_neg else frac
    if isinstance(expr, sp.Tuple):
        sep = _r(", ", plain=True, preserve=True)
        return _d(sep.join(_expr_to_omml(arg) for arg in expr.args))
    if isinstance(expr, sp.Abs):
        return _d(_expr_to_omml(expr.args[0]), beg="|", end="|")
    if isinstance(expr, sp.factorial):
        arg = expr.args[0]
        arg_xml = _d(_expr_to_omml(arg)) if isinstance(arg, (sp.Add, sp.Mul)) else _expr_to_omml(arg)
        return f"{arg_xml}{_r('!', plain=True)}"
    if isinstance(expr, sp.Pow):
        return _render_pow(expr)
    if isinstance(expr, sp.Mul):
        return _render_mul(expr)
    if isinstance(expr, sp.Add):
        return _render_add(expr)
    if isinstance(expr, sp.Function):
        return _render_func(expr)
    raise NotImplementedError(f"Unsupported node type: {type(expr)}")


def to_omml(text: str) -> str | None:
    """Convert open math formula string to OMML XML (<m:oMath>...</m:oMath>)."""
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        statement = parse_statement(text, evaluate=False)
        clauses_xml: list[str] = []
        for clause in statement.clauses:
            parts = [_expr_to_omml(clause.operands[0])]
            for op, operand in zip(clause.ops, clause.operands[1:]):
                sym = _RELOPS.get(op, op)
                parts.append(_r(sym, plain=True))
                parts.append(_expr_to_omml(operand))
            clauses_xml.append("".join(parts))

        body = clauses_xml[0]
        for conn, c_xml in zip(statement.connectors, clauses_xml[1:]):
            txt = _CONNECTORS.get(conn, f" {conn} ")
            body += _r(txt, plain=True, preserve=True) + c_xml
        return f"<m:oMath>{body}</m:oMath>"
    except (MathSyntaxError, NotImplementedError):
        return None
