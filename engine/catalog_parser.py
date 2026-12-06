"""Bounded recursive-descent expression parser for the math-v1 scope."""
from __future__ import annotations

import re
from typing import Any


class InvalidMath(ValueError):
    pass


class UnsupportedMath(ValueError):
    pass


def _sympy():
    try:
        import sympy
    except ImportError as exc:
        raise UnsupportedMath("SymPy dependency is unavailable") from exc
    return sympy


_TOKEN = re.compile(r"\s*(?:(\d+(?:\.\d+)?)|([A-Za-z][A-Za-z0-9]*)|([+\-*/^()]))")


class _Parser:
    def __init__(self, text: Any, symbols: dict | None = None):
        if isinstance(text, bool) or not isinstance(text, (str, int, float)):
            raise InvalidMath("Expression must be a number or string")
        self.sp = _sympy()
        self.symbols = symbols or {}
        expression = str(text).strip()
        if not expression or len(expression) > 500:
            raise InvalidMath("Expression is empty or too long")
        self.tokens = []
        at = 0
        while at < len(expression):
            match = _TOKEN.match(expression, at)
            if not match:
                raise InvalidMath(f"Expression contains a forbidden token: {expression[at:at + 12].strip()!r}")
            token = next(group for group in match.groups() if group is not None)
            if len(token) > 24 or len(self.tokens) >= 200:
                raise InvalidMath("Expression exceeds complexity limits")
            self.tokens.append(token)
            at = match.end()
        self.at = 0
        self.depth = 0

    def peek(self):
        return self.tokens[self.at] if self.at < len(self.tokens) else None

    def take(self):
        token = self.peek()
        self.at += 1
        return token

    def parse(self):
        result = self.sum()
        if self.peek() is not None or result.has(self.sp.zoo, self.sp.nan, self.sp.oo, -self.sp.oo):
            raise InvalidMath("Invalid or nonfinite expression")
        if result.is_real is False:
            raise InvalidMath("Nonreal expression is outside math-v1")
        return result

    def sum(self):
        result = self.product()
        while self.peek() in ("+", "-"):
            operator = self.take()
            term = self.product()
            result = result + term if operator == "+" else result - term
        return result

    def product(self):
        result = self.unary()
        while self.peek() in ("*", "/"):
            operator = self.take()
            factor = self.unary()
            if operator == "/" and factor == 0:
                raise InvalidMath("Division by zero")
            if operator == "/" and factor.free_symbols:
                raise UnsupportedMath("Variable denominators require unsupported domain checks")
            result = result * factor if operator == "*" else result / factor
        return result

    def unary(self):
        if self.peek() in ("+", "-"):
            sign = self.take()
            self.depth += 1
            if self.depth > 32:
                raise InvalidMath("Expression nesting exceeds limit")
            value = self.unary()
            self.depth -= 1
            return value if sign == "+" else -value
        return self.power()

    def power(self):
        result = self.atom()
        if self.peek() == "^":
            self.take()
            exponent = self.unary()
            if exponent.is_Integer is not True or abs(exponent) > 12:
                raise InvalidMath("Only bounded integer exponents are supported")
            if exponent < 0 and result.free_symbols:
                raise UnsupportedMath("Negative variable powers require unsupported domain checks")
            result = result ** exponent
        return result

    def atom(self):
        self.depth += 1
        if self.depth > 32:
            raise InvalidMath("Expression nesting exceeds limit")
        token = self.take()
        if token is None:
            raise InvalidMath("Incomplete expression")
        if token == "(":
            result = self.sum()
            if self.take() != ")":
                raise InvalidMath("Unmatched parentheses")
        elif token == "sqrt":
            if self.take() != "(":
                raise InvalidMath("sqrt requires parentheses")
            argument = self.sum()
            if self.take() != ")" or argument.is_negative:
                raise InvalidMath("Invalid square root")
            if argument.free_symbols:
                raise UnsupportedMath("Variable square roots require unsupported domain checks")
            result = self.sp.sqrt(argument)
        elif token == "pi":
            result = self.sp.pi
        elif token in self.symbols:
            result = self.symbols[token]
        elif re.fullmatch(r"\d+(?:\.\d+)?", token):
            result = self.sp.Rational(token)
        else:
            raise InvalidMath("Unregistered symbol or function")
        self.depth -= 1
        return result


def parse_expression(text: Any, variables: tuple[str, ...] = ()):
    """Public safe parser, useful for preflight and regression tests."""
    sp = _sympy()
    symbols = {name: sp.Symbol(name, real=True) for name in variables if re.fullmatch(r"[a-z]", name)}
    if len(symbols) != len(variables):
        raise InvalidMath("Variables must be unique single lowercase letters")
    return _Parser(text, symbols).parse()


def _equal(a, b) -> bool:
    return _sympy().simplify(a - b) == 0
