"""Safe general math grammar for open curriculum problems: no eval, bounded size, whitelisted names.

Grammar (shared with provider prompts through OPEN_GRAMMAR):
  statement := clause (("and" | "or" | "," | a sentence word) clause)*
  clause := expr (relop expr)*      relop := = | != | < | <= | > | >=
  implicit multiplication: 2x, 3(x+1), x(x-1); a written dot product stays a dot: a·b, dot(a, b)
  subscripts a_n, x_1; derivatives f'(x), f''(a); absolute value |x| or abs(x)
  function values f(x), g(2), P(1), P(X<=8), P(2<=X<=5): f g h F G P Q R before a parenthesis name a function (not
  checked); a capital letter before a coordinate list names a point or a distribution: A(1, 2), N(50, 4) (not checked)
  ratios a:b (not checked); approximately equal ~= or ≈ (checked within 3%)
  vectors vec(a), vec(AB)
  square brackets around an expression that itself holds parentheses group like parentheses: 2[(x+1)^2-3]
  names: single letters (e, i are constants), greek words, pi, e, i, oo, and FUNCTIONS below.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

MAX_CHARS, MAX_TOKENS, MAX_DEPTH, MAX_DIGITS = 800, 400, 40, 30
_TOKEN = re.compile(r"\s*(?:(\d+(?:\.\d+)?)|([A-Za-z]'+(?=\s*\())"
                    r"|([A-Za-z]_(?:\{[A-Za-z0-9+\-]{1,8}\}|\d+|[A-Za-z])(?![A-Za-z0-9_]))"
                    r"|([A-Z]'+[A-Z]'*(?![A-Za-z0-9_(]))|([A-Za-z][A-Za-z0-9_]*'*)|(<=|>=|!=|~=|[-+*/^(),=<>!|{}\[\]:·]))")
_SUBSCRIPT = re.compile(r"[A-Za-z]_(?:\{[A-Za-z0-9+\-]{1,8}\}|\d+|[A-Za-z])")
_PRIME = re.compile(r"[A-Za-z]'+")
_UNICODE = {"≤": "<=", "≥": ">=", "≠": "!=", "≈": "~=", "×": "*", "÷": "/", "−": "-", "π": "pi",
            "√": " sqrt", "∞": "oo", "²": "^2", "³": "^3"}
# A Greek letter is a name of its own: tanθ is tan theta and 2φ is 2 phi, never the one unknown name "tantheta"
_UNICODE_GREEK = {"θ": "theta", "α": "alpha", "β": "beta", "γ": "gamma", "φ": "phi", "ϕ": "phi", "ω": "omega",
                  "λ": "lam", "μ": "mu", "σ": "sigma", "ρ": "rho", "τ": "tau"}
GREEK = frozenset({"alpha", "beta", "gamma", "theta", "phi", "omega", "lam", "mu", "sigma", "rho", "tau"})
_GREEK_SUBSCRIPT = re.compile(r"(?:" + "|".join(sorted(GREEK)) + r")_(?:\d+|[A-Za-z])")
# English sentence words a model slips into a formula ("…, so x=12"). Read as names they printed as products of their
# letters ("s o x = 12", 2026-10-30); they separate clauses like a comma instead.
CONNECTOR_WORDS = frozenset({"so", "thus", "hence", "therefore", "then"})
RELOPS = ("=", "!=", "<", "<=", ">", ">=", "~=")  # ~= (≈) is approximate: checked within APPROX_TOLERANCE
OPEN_GRAMMAR = (
    "Write every formula in this ASCII grammar: + - * / ^ ( ) , and relations = != < <= > >= (3!=6 is a factorial and an equals sign; write not equal with spaces, a != b); chains like "
    "-1<=x<3; join alternatives with 'or'/'and'. Implicit products like 2x are allowed. Square brackets around an "
    "expression that has parentheses group like parentheses (2[(x+1)^2-3]); they never mean an interval, a list or "
    "the greatest integer (floor(x)), and an evaluated antiderivative is written as the difference F(b)-F(a), not "
    "[F(x)]_a^b. Names: single letters "
    "(e is Euler's number, i is the imaginary unit), greek words (theta, alpha, ...), pi, oo; subscripts like a_n, x_1, a_{n+1}, theta_1; "
    "derivatives f'(x), f''(a); function values f(x), g(2), P(1), P(X<=8), P(2<=X<=5) (f g h F G P Q R before a "
    "parenthesis; x(x+1) is a product); a point or a distribution as a capital letter before its list, A(1, 2), "
    "N(50, 4) (C, P and H before two numbers are a combination or permutation: write such a point P=(1, 2)); a "
    "rule given by cases joins each case to its condition with 'and' and the cases with 'or' "
    "(a_{n+1}=2*a_n and a_n<7 or a_{n+1}=a_n-7 and a_n>=7); ratios 2:3; ~= for approximate values (log(3,2)~=0.48/0.30), never = ; "
    "absolute value |x| or abs(x). Vectors: vec(a) (arrowed vector a), vec(AB) (the vector from A to B); write a dot "
    "product with · (vec(a)·vec(b)) or dot(vec(a),vec(b)), never as a product without the dot. Functions: "
    "sqrt(x), root(x,n), sin cos tan asin acos atan, ln(x), log(x) (base 10), log(x,b) (base b), exp(x), "
    "abs(x), floor(x), ceil(x), factorial(n), C(n,k), P(n,k), H(n,k), gcd(a,b), lcm(a,b), diff(f,x) or "
    "diff(f,x,n), integrate(f,x) or integrate(f,x,a,b), limit(f,x,a), limit_left(f,x,a), limit_right(f,x,a), "
    "sum(f,k,a,b), conjugate(z), re(z), im(z). No other names, no LaTeX, no units.")


class MathSyntaxError(ValueError):
    pass


@dataclass(frozen=True)
class Clause:
    operands: tuple  # sympy expressions
    ops: tuple       # relation operators between operands


@dataclass(frozen=True)
class Statement:
    clauses: tuple
    connectors: tuple  # "and"/"or" between clauses


def _sp():
    import sympy
    return sympy


def _display_classes():
    """Unevaluated nodes that print in Korean textbook notation."""
    sp = _sp()

    def node(name, template, nargs=2):
        def latex(self, printer, exp=None):
            return _powered(template.format(*(printer._print(arg) for arg in self.args)), exp)
        return type(name, (sp.Function,), {"nargs": nargs, "_latex": latex})
    return {"C": node("KC", r"{{}}_{{{0}}}\mathrm{{C}}_{{{1}}}"), "P": node("KP", r"{{}}_{{{0}}}\mathrm{{P}}_{{{1}}}"),
            "H": node("KH", r"{{}}_{{{0}}}\mathrm{{H}}_{{{1}}}"), "log": node("KLog", r"\log_{{{1}}}{{{0}}}"),
            # Natural log keeps its own name on display; sympy.log alone would print ln(x) as log(x) (base 10).
            "ln": node("KLn", r"\ln{{\left({0} \right)}}", nargs=1)}


_DISPLAY = None


_PRIME_CLASSES: dict = {}
# Textbook function names: before "(" these are function values f(x), not products f*x. C, P and H with two
# arguments stay combinations; P(1) with one argument is a polynomial value.
FUNCTION_LETTERS = frozenset("fghFGPQR")


def _prime_function(sp, token):
    """Undefined function for f'(x): never evaluated, so checks treat relations containing it as open."""
    name = f"{token[0]}_prime{len(token) - 1}"
    if name not in _PRIME_CLASSES:
        def latex(self, printer, exp=None):
            return _powered(token + "(" + ", ".join(printer._print(arg) for arg in self.args) + ")", exp, braces=True)
        _PRIME_CLASSES[name] = sp.Function(name, _latex=latex)
    return _PRIME_CLASSES[name]


_VALUE_CLASSES: dict = {}


def _powered(tex, exp, braces=False):
    """sympy passes exp when printing a power of a custom node; f(x)^2 reads {f(x)}^2 as in textbooks."""
    if exp is None:
        return tex
    return (r"\left\{" + tex + r"\right\}" if braces else r"\left(" + tex + r"\right)") + "^{" + exp + "}"
BARE_FUNCTIONS = frozenset({"ln", "log", "sin", "cos", "tan", "exp"})


def _ratio(sp):
    if "ratio" not in _VALUE_CLASSES:
        def latex(self, printer, exp=None):
            return _powered(" : ".join(printer._print(arg) for arg in self.args), exp)
        _VALUE_CLASSES["ratio"] = sp.Function("ratio", _latex=latex)
    return _VALUE_CLASSES["ratio"]


def _function_value(sp, token):
    """Undefined function f for f(x), printed as written: f(x), not f{\\left(x \\right)}."""
    if token not in _VALUE_CLASSES:
        def latex(self, printer, exp=None):
            return _powered(token + "(" + ", ".join(printer._print(arg) for arg in self.args) + ")", exp, braces=True)
        _VALUE_CLASSES[token] = sp.Function(token, _latex=latex)
    return _VALUE_CLASSES[token]


_CHAIN_TEX = {"=": "=", "!=": r"\neq", "<": "<", "<=": r"\leq", ">": ">", ">=": r"\geq"}


def _chain(sp):
    """A chain of relations inside a function value, P(2<=X<=5): operands and operators in turn, printed as written.
    It is no sympy relation and no function, so nothing evaluates it and the tree-based export converters leave the
    formula to their fallback, as they do for the single relation of P(X<=8)."""
    if "chain" not in _VALUE_CLASSES:
        def latex(self, printer):
            return " ".join(_CHAIN_TEX[str(arg)] if index % 2 else printer._print(arg)
                            for index, arg in enumerate(self.args))
        _VALUE_CLASSES["chain"] = type("Chain", (sp.Basic,), {"_latex": latex})
    return _VALUE_CLASSES["chain"]


def _written_parenthesis(sp):
    """The parenthesis written right after a name, kept on display: E(S^2) and E(S)^2 are different statements, and
    printed as the products the checks read (E S^{2} both times) the explanation showed a false one (2026-11-15).
    The class has no name, so the tree-based export converters print it as a bare parenthesis too."""
    if "paren" not in _VALUE_CLASSES:
        def latex(self, printer, exp=None):
            tex = r"\left(" + printer._print(self.args[0]) + r"\right)"
            return tex if exp is None else tex + "^{" + exp + "}"
        _VALUE_CLASSES["paren"] = type("", (sp.Function,), {"nargs": 1, "_latex": latex})
    return _VALUE_CLASSES["paren"]


def _vector(sp):
    """vec(a) prints \\vec{a}; vec(AB) (two capital letters, the segment name) prints \\overrightarrow{AB}."""
    if "vec" not in _VALUE_CLASSES:
        def latex(self, printer, exp=None):
            argument = self.args[0]
            letters = [str(arg) for arg in argument.args] if isinstance(argument, sp.Mul) else []
            if len(letters) == 2 and all(letter.isupper() and len(letter) == 1 for letter in letters):
                return _powered(r"\overrightarrow{" + "".join(letters) + "}", exp)
            return _powered(r"\vec{" + printer._print(argument) + "}", exp)
        _VALUE_CLASSES["vec"] = sp.Function("vec", _latex=latex)
    return _VALUE_CLASSES["vec"]


def _dot_product(sp):
    """dot(a, b) prints a \\cdot b (the written dot product, never a juxtaposition)."""
    if "dot" not in _VALUE_CLASSES:
        def latex(self, printer, exp=None):
            def shown(argument):
                tex = printer._print(argument)
                if isinstance(argument, sp.Add) or (argument.is_number and argument.is_negative) or (
                        isinstance(argument, sp.Mul) and argument.could_extract_minus_sign()):
                    return r"\left(" + tex + r"\right)"  # 2·(x+1) is not 2 \cdot x + 1
                return tex
            return _powered(r" \cdot ".join(shown(argument) for argument in self.args), exp)
        _VALUE_CLASSES["dot"] = sp.Function("dot", _latex=latex)
    return _VALUE_CLASSES["dot"]


def _numbers_take_a_dot():
    """Unevaluated products print a dot before every number (b*0 -> b \\cdot 0, not b 0).

    sympy separates factors with \\cdot only between two numbers; a written product like b*0 or x*2 then reads as
    a juxtaposition. Products sympy builds itself put numbers first, so this changes only written forms.
    """
    import importlib
    latex_module = importlib.import_module("sympy.printing.latex")  # the package attribute is the function
    _search, match = latex_module._between_two_numbers_p
    latex_module._between_two_numbers_p = (re.compile(r"[0-9A-Za-z)}][} ]*$"), match)


def _functions(sp, evaluate=True):
    def symbol(arg):
        if not isinstance(arg, sp.Symbol):
            raise MathSyntaxError("Second argument must be a variable")
        return arg

    def limit(direction):
        return lambda f, x, a: sp.Limit(f, symbol(x), a, dir=direction)
    table = {
        "sqrt": (1, 1, sp.sqrt), "root": (2, 2, sp.root), "exp": (1, 1, sp.exp), "ln": (1, 1, sp.log),
        "log": (1, 2, lambda x, b=10: sp.log(x, b)), "abs": (1, 1, sp.Abs), "floor": (1, 1, sp.floor),
        "ceil": (1, 1, sp.ceiling), "sin": (1, 1, sp.sin), "cos": (1, 1, sp.cos), "tan": (1, 1, sp.tan),
        "asin": (1, 1, sp.asin), "acos": (1, 1, sp.acos), "atan": (1, 1, sp.atan),
        "factorial": (1, 1, sp.factorial), "C": (2, 2, sp.binomial), "P": (2, 2, sp.ff),
        "H": (2, 2, lambda n, k: sp.binomial(n + k - 1, k)), "gcd": (2, 2, sp.gcd), "lcm": (2, 2, sp.lcm),
        "conjugate": (1, 1, sp.conjugate), "re": (1, 1, sp.re), "im": (1, 1, sp.im),
        "diff": (2, 3, lambda f, x, n=1: sp.Derivative(f, (symbol(x), n))),
        "integrate": (2, 4, lambda f, x, a=None, b=None: sp.Integral(f, symbol(x)) if a is None
                      else sp.Integral(f, (symbol(x), a, b))),
        "limit": (3, 3, limit("+-")), "limit_left": (3, 3, limit("-")), "limit_right": (3, 3, limit("+")),
        "sum": (4, 4, lambda f, k, a, b: sp.Sum(f, (symbol(k), a, b))),
        # A vector and a dot product are display notation: checks read the plain product, so verification is unchanged.
        "vec": (1, 1, (lambda value: value) if evaluate else _vector(sp)),
        "dot": (2, 2, (lambda left, right: left * right) if evaluate else _dot_product(sp)),
    }
    if not evaluate:
        global _DISPLAY
        _DISPLAY = _DISPLAY or _display_classes()
        table.update({name: (2, 2, cls) for name, cls in _DISPLAY.items() if name not in ("log", "ln")})
        table["ln"] = (1, 1, _DISPLAY["ln"])
        table["log"] = (1, 2, lambda x, b=None: sp.log(x) if b is None else _DISPLAY["log"](x, b))
    return table


_SQUARE = ("Square brackets only group an expression that has parentheses, like 2[(x+1)^2-3]; write an interval as "
           "an inequality, a list with commas and no brackets, and the greatest integer as floor(x)")


def _factorial_before(previous: str, tokens: list[str]) -> bool:
    """Whether a "!=" written right after `previous` (no space) is a factorial and an equals sign: after a number,
    another factorial, or a parenthesised expression that is not a function's argument list."""
    if previous.isdigit() or previous == "!":
        return True
    if previous != ")":
        return False
    depth = 0
    for index in range(len(tokens) - 1, -1, -1):
        depth += (tokens[index] == ")") - (tokens[index] == "(")
        if depth == 0:
            return not (index and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", tokens[index - 1]))
    return False


def _tokenize(text: Any) -> list[str]:
    if isinstance(text, bool) or not isinstance(text, (str, int, float)):
        raise MathSyntaxError("Formula must be a string or number")
    text = str(text).strip()
    # √3 and √x take the number or letter right after the sign; √(x+1) keeps its brackets (2√3 was the unknown name
    # sqrt3, 2027 수능 round)
    text = re.sub(r"√\s*(\d+(?:\.\d+)?|[A-Za-z](?![A-Za-z]))", r" sqrt(\1)", text)
    for old, new in _UNICODE.items():
        text = text.replace(old, new)
    for old, new in _UNICODE_GREEK.items():
        # θ_1 stays one name (theta_1); elsewhere the letter stands apart from what it touches
        text = text.replace(f"{old}_", f" {new}_").replace(old, f" {new} ")
    text = text.strip()
    if not text or len(text) > MAX_CHARS:
        raise MathSyntaxError("Formula is empty or too long")
    tokens, at = [], 0
    square: list[list] = []  # open groups, innermost last: [is a square bracket, holds a parenthesis]
    while at < len(text):
        match = _TOKEN.match(text, at)
        if not match:
            if tokens and text[at] == "_" and text[at - 1] == "]":
                raise MathSyntaxError("[F(x)]_a^b is not in the grammar; write the difference F(b)-F(a) with the "
                                      "values put in")
            raise MathSyntaxError(f"Forbidden character near '{text[at:at + 8]}'")
        token = next(g for g in match.groups() if g is not None)
        if token == "!=" and at and _factorial_before(text[at - 1], tokens):
            # 3!=6 is a factorial and an equals sign. 5!/3!=120/6=20 was read as 5!/3 != 20 and a correct path was
            # refused (QA 2026-11-16). After a letter or a function call it stays "not equal" (x!=0, f(x)!=0).
            tokens.append("!")
            at += 1
            continue
        # Square brackets group like parentheses only where they can mean nothing else: paired with each other,
        # around one expression that itself holds a parenthesis (2[(x+1)^2-3]). [a, b] stays an interval or a list
        # and [x] the greatest integer, neither of which the grammar reads, so both are refused as before.
        if token in ("(", "{", "["):
            if square:
                square[-1][1] = True
            square.append([token == "[", False])
        elif token in (")", "}", "]"):
            if square and (square[-1][0] != (token == "]") or (token == "]" and not square[-1][1])) or (
                    token == "]" and not square):
                raise MathSyntaxError(_SQUARE)
            if square:
                square.pop()
        elif token == "," and square and square[-1][0]:
            raise MathSyntaxError(_SQUARE)
        # LaTeX-style grouping such as 2^{x-1}, and square brackets that group
        token = {"{": "(", "}": ")", "[": "(", "]": ")"}.get(token, token)
        if re.fullmatch(r"\d+(?:\.\d+)?", token) and len(token) > MAX_DIGITS:
            raise MathSyntaxError("Number is too long")
        if token in CONNECTOR_WORDS:
            token = ","
        if token == "," and tokens and tokens[-1] == ",":
            at = match.end()
            continue  # "…, so …" is one separator, not an empty clause between two of them
        tokens.append(token)
        at = match.end()
    if any(is_square for is_square, _ in square):
        raise MathSyntaxError(_SQUARE)
    if len(tokens) > MAX_TOKENS:
        raise MathSyntaxError("Formula exceeds complexity limits")
    return tokens


class _Parser:
    def __init__(self, text, evaluate):
        self.sp, self.tokens, self.at, self.depth, self.evaluate = _sp(), _tokenize(text), 0, 0, evaluate
        self.in_bar = False
        self.keep_parenthesis = False
        self.functions = _functions(self.sp, evaluate)

    def peek(self):
        return self.tokens[self.at] if self.at < len(self.tokens) else None

    def _argument_count(self) -> int:
        """Top-level comma-separated arguments inside the parenthesis at the cursor."""
        depth, count = 0, 1
        for token in self.tokens[self.at:]:
            if token == "(":
                depth += 1
            elif token == ")":
                depth -= 1
                if depth == 0:
                    return count
            elif token == "," and depth == 1:
                count += 1
        return count

    def take(self, expected=None):
        token = self.peek()
        if expected is not None and token != expected:
            raise MathSyntaxError(f"Expected '{expected}' but found '{token}'")
        self.at += 1
        return token

    def statement(self):
        clauses, connectors = [self.clause()], []
        while self.peek() in ("and", "or", ","):  # "," lists separate formulas: 5, 6 or x=1, y=2
            connectors.append(self.take())
            clauses.append(self.clause())
        if self.peek() is not None:
            raise MathSyntaxError(f"Unexpected '{self.peek()}'")
        return Statement(tuple(clauses), tuple(connectors))

    def clause(self):
        operands, ops = [self.ratio()], []
        while self.peek() in RELOPS:
            ops.append(self.take())
            operands.append(self.ratio())
        return Clause(tuple(operands), tuple(ops))

    def event(self):
        """A function argument, which may be a relation as in a probability P(X<=8)."""
        operands, ops = [self.sum()], []
        while self.peek() in RELOPS and self.peek() != "~=":
            ops.append(self.take())
            operands.append(self.sum())
        if not ops:
            return operands[0]
        if len(ops) == 1:
            return self.sp.Rel(operands[0], operands[1], {"=": "=="}.get(ops[0], ops[0]), evaluate=False)
        # P(2<=X<=5): the chain is one event, written as it is and never evaluated
        parts = [operands[0]]
        for op, operand in zip(ops, operands[1:]):
            parts += [self.sp.core.symbol.Str(op), operand]
        return _chain(self.sp)(*parts)

    def ratio(self):
        """a:b as written in textbooks; a relation with a ratio is never checked (it stays open)."""
        terms = [self.sum()]
        while self.peek() == ":":
            self.take()
            terms.append(self.sum())
        return terms[0] if len(terms) == 1 else _ratio(self.sp)(*terms)

    def sum(self):
        terms = [self.product()]
        while self.peek() in ("+", "-"):
            operator = self.take()
            terms.append(self.product() if operator == "+" else self.negate(self.product()))
        return terms[0] if len(terms) == 1 else self.sp.Add(*terms, evaluate=self.evaluate)

    def negate(self, value):
        # -0 would print as "+ 0" and lose the written subtraction, so zero keeps an explicit sign.
        if value.is_Number and (value != 0 or self.evaluate):
            return -value
        return self.sp.Mul(-1, value, evaluate=self.evaluate)

    def product(self):
        factors, divisors = [self.unary()], []
        while True:
            token = self.peek()
            if token in ("*", "/", "·"):
                self.take()
                if divisors and token != "/":  # a/b*c is (a/b)*c, so 1/3*pi shows as pi/3, not (1 pi)/3
                    factors, divisors = [self._fraction(factors, divisors)], []
                if token == "/":
                    divisors.append(self.unary())
                elif token == "·" and not self.evaluate:
                    # A written dot product keeps its dot: a·b is \vec-ish "a \cdot b", never the juxtaposition "a b"
                    # (display only; checks read the same product as *).
                    factors.append(_dot_product(self.sp)(factors.pop(), self.unary()))
                else:
                    factors.append(self.unary())
            elif token is not None and (token == "(" or re.fullmatch(r"[A-Za-z](?:\w*|'+)", token)
                                        or (token == "|" and not self.in_bar)) \
                    and token not in ("and", "or"):
                if divisors:
                    factors, divisors = [self._fraction(factors, divisors)], []
                # Display only: a parenthesis written right after a name stays written (E(S^2), sigma(X), xf(x))
                self.keep_parenthesis = (token == "(" and not self.evaluate
                                         and re.fullmatch(r"[A-Za-z].*", self.tokens[self.at - 1] or "") is not None)
                factors.append(self.power())  # implicit product such as 2x or 3(x+1)
            else:
                break
        return self._fraction(factors, divisors)

    def _fraction(self, factors, divisors):
        # Evaluated, a coordinate list is a value of its own, never a factor: sympy would multiply 2(1,2) or A(1,2,3)
        # into nonsense or crash (AttributeError on Tuple) instead of reporting a syntax error. Display keeps the
        # written product, so N(50, 100) still prints as a distribution.
        if self.evaluate and len(factors) == 2 and not divisors and isinstance(factors[1], self.sp.Tuple) \
                and isinstance(factors[0], self.sp.Symbol) and re.fullmatch(r"[A-Z]", factors[0].name):
            # A(1, 2), N(50, 4): a capital letter right before a coordinate list names the point or the distribution.
            # It has no value, so a relation with it stays open instead of refusing the textbook way to write a point
            # (2022 수능 dogfood, 2026-12-13: $A(0, 0, 0)$ was refused and only A=(0, 0, 0) passed)
            return _function_value(self.sp, factors[0].name)(*factors[1])
        if self.evaluate and len(factors) + len(divisors) > 1 \
                and any(isinstance(f, self.sp.Tuple) for f in (*factors, *divisors)):
            raise MathSyntaxError("A coordinate list such as (1, 2) cannot be multiplied; write a point as A=(1, 2)")
        result = factors[0] if len(factors) == 1 else self.sp.Mul(*factors, evaluate=self.evaluate)
        if not divisors:
            return result
        denominator = divisors[0] if len(divisors) == 1 else self.sp.Mul(*divisors, evaluate=self.evaluate)
        reciprocal = self.sp.Pow(denominator, -1, evaluate=self.evaluate)
        return reciprocal if result == 1 else self.sp.Mul(result, reciprocal, evaluate=self.evaluate)

    def unary(self):
        if self.peek() in ("+", "-"):
            sign = self.take()
            value = self.nested(self.unary)
            return value if sign == "+" or value == 0 else self.negate(value)
        return self.power()

    def power(self):
        base = self.postfix()
        return self.power_of(base) if self.peek() == "^" else base

    def power_of(self, base):
        if self.peek() == "^":
            self.take()
            exponent = self.nested(self.unary)
            if isinstance(base, self.sp.Tuple) or isinstance(exponent, self.sp.Tuple):
                raise MathSyntaxError("A coordinate list such as (1, 2) has no power")
            # Compare a numeric value: unevaluated parses (to_latex) keep forms like -1+0, whose abs() > 1000 is a
            # Relational, not a bool. Display nodes such as ln(3) in e^ln(3) have no numeric value; complex() raised
            # TypeError there and discarded a verified draft (2026-10-24). Such a power is only printed, never computed.
            # A display node inside a larger exponent (e^(-4/3*ln(2))) fails further down in evalf, with whatever
            # the node lacks (NotImplementedError, KeyError, RecursionError): two verified drafts were lost to it
            # in the narration check (QA 2026-11-15).
            try:
                too_large = exponent.is_number and abs(complex(exponent.evalf())) > 1000
            except (TypeError, NotImplementedError, KeyError, AttributeError, ValueError, RecursionError):
                too_large = self.evaluate
            if too_large:
                raise MathSyntaxError("Exponent is too large")
            return self.sp.Pow(base, exponent, evaluate=self.evaluate)
        return base

    def postfix(self):
        value = self.nested(self.atom)
        while self.peek() == "!":
            self.take()
            value = self.sp.factorial(value)
        return value

    def nested(self, parse):
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise MathSyntaxError("Formula nesting exceeds limit")
        try:
            return parse()
        finally:
            self.depth -= 1

    def atom(self):
        sp, token = self.sp, self.take()
        keep_parenthesis, self.keep_parenthesis = self.keep_parenthesis, False
        if token is None:
            raise MathSyntaxError("Incomplete formula")
        if token == "(":
            items = [self.sum()]
            while self.peek() == ",":  # ordered pair or vector
                self.take()
                items.append(self.sum())
            self.take(")")
            if len(items) == 1:
                return _written_parenthesis(sp)(items[0]) if keep_parenthesis else items[0]
            return sp.Tuple(*items)
        if token == "|":  # |expr|, not nested
            if self.in_bar:
                raise MathSyntaxError("Nested absolute value bars are not supported")
            self.in_bar = True
            try:
                value = self.sum()
                self.take("|")
            finally:
                self.in_bar = False
            return sp.Abs(value)
        if _PRIME.fullmatch(token) and self.peek() == "(":
            build = _prime_function(sp, token)
            self.take("(")
            args = [self.sum()]
            while self.peek() == ",":
                self.take()
                args.append(self.sum())
            self.take(")")
            return build(*args)
        if re.fullmatch(r"\d+(?:\.\d+)?", token):
            return sp.Rational(token) if self.evaluate else sp.Float(token) if "." in token else sp.Integer(token)
        constants = {"pi": sp.pi, "e": sp.E, "i": sp.I, "oo": sp.oo}
        if token in constants:
            return constants[token]
        if token in FUNCTION_LETTERS | {"C", "H"} and self.peek() == "(" and (
                token not in self.functions or self._argument_count() != self.functions[token][0]):
            if token not in FUNCTION_LETTERS and self._argument_count() < 3:
                raise MathSyntaxError(f"{token} takes 2 arguments")
            self.take("(")
            args = [self.event()]
            while self.peek() == ",":
                self.take()
                args.append(self.event())
            self.take(")")
            return _function_value(sp, token)(*args)  # never evaluated, so relations with it stay open for checks
        if token in BARE_FUNCTIONS and self.peek() not in ("(", None):
            # ln x, sin 2, log 100: a bare single argument only; ln x^2 or sin 2x need parentheses.
            argument = self.postfix()
            following = self.peek()
            if following == "^" or following == "(" or (following is not None and re.fullmatch(r"[A-Za-z0-9]\w*", following)
                                                       and following not in ("and", "or")):
                raise MathSyntaxError(f"Write {token}(...) with parentheses for a longer argument")
            return self.functions[token][2](argument)
        # One-letter functions (C, P, H) need their parenthesis; alone they are names such as point C.
        if token in self.functions and (len(token) > 1 or self.peek() == "("):
            low, high, build = self.functions[token]
            self.take("(")
            args = [self.sum()]
            while self.peek() == ",":
                self.take()
                args.append(self.sum())
            self.take(")")
            if not low <= len(args) <= high:
                raise MathSyntaxError(f"{token} takes {low}-{high} arguments")
            if token in ("diff", "integrate", "limit", "limit_left", "limit_right", "sum"):
                with sp.evaluate(True):  # these nodes stay unevaluated anyway; avoids a stray Mul(1, f)
                    return build(*args)
            return build(*args)
        if (re.fullmatch(r"[a-z]", token) and token not in ("e", "i") and self.peek() == "("
                and self.at + 2 < len(self.tokens) and self.tokens[self.at + 2] == ")"
                and re.fullmatch(r"\d+|[A-Za-z]|[A-Za-z]_?\d", self.tokens[self.at + 1])):
            # v(0), x(t), v(c): a letter before one number or name in parentheses is a function value as the
            # textbook writes it (velocity, position), never v*0. v(0)*v(1)<0 was refused as "0 < 0 is false" in a
            # 수능 explanation (2026-12-13). x(x-6) with more inside stays a product; the value stays open for checks.
            self.take("(")
            argument = self.event()
            self.take(")")
            return _function_value(sp, token)(argument)
        if (re.fullmatch(r"[A-Za-z]|[A-Z]'+", token) or token in GREEK or _SUBSCRIPT.fullmatch(token)
                or _GREEK_SUBSCRIPT.fullmatch(token)):
            return sp.Symbol(token)  # F' is a point of its own (the other focus); x' alone stays outside the grammar
        if re.fullmatch(r"[A-Z]'*[A-Z]'*", token) and "'" in token:
            # PF', A'B': a segment to a primed point is one name, its length, and prints as written (live run I,
            # 2026-12-06). Read as a product it printed as \overline{FF}'.
            return sp.Symbol(token)
        if re.fullmatch(r"[A-Za-z]{2,3}", token):  # px, abc: a product of single-letter names
            letters = [constants.get(c, sp.Symbol(c)) for c in re.findall(r"pi|[A-Za-z]", token)]
            if token[-1] in "fgh" and self.peek() == "(" and not token.endswith("pi"):
                # xf(x) is x times the function value f(x), as x f(x) already reads; never the product x*f*x
                self.take("(")
                args = [self.event()]
                while self.peek() == ",":
                    self.take()
                    args.append(self.event())
                self.take(")")
                letters[-1] = self.power_of(_function_value(sp, token[-1])(*args))
            elif self.peek() == "^":
                # ax^2 is a*x^2 and pir^2 is pi*r^2: the exponent belongs to the last letter, not the whole name.
                letters[-1] = self.power_of(letters[-1])
            return letters[0] if len(letters) == 1 else sp.Mul(*letters, evaluate=self.evaluate)
        raise MathSyntaxError(f"Unknown name '{token}' (use single letters, e.g. x*y, or listed functions)")


def parse_statement(text: Any, evaluate: bool = True) -> Statement:
    """Parse a formula; evaluate=False keeps the written form for display."""
    sp = _sp()
    with sp.evaluate(evaluate):
        return _Parser(text, evaluate).statement()


_DOT_READY = False


def to_latex(text: Any) -> str:
    """Deterministic display: the written form, never a simplified or reordered one."""
    global _DOT_READY
    sp = _sp()
    if not _DOT_READY:
        _numbers_take_a_dot()
        _DOT_READY = True
    statement = parse_statement(text, evaluate=False)
    symbols = {"=": "=", "!=": r"\ne", "<": "<", "<=": r"\le", ">": ">", ">=": r"\ge", "~=": r"\approx"}
    clauses = []
    for clause in statement.clauses:
        parts = [sp.latex(clause.operands[0], order="none", fold_func_brackets=True)]
        for op, operand in zip(clause.ops, clause.operands[1:]):
            parts += [symbols[op], sp.latex(operand, order="none", fold_func_brackets=True)]
        clauses.append(" ".join(parts))
    words = {"and": r"\text{ 그리고 }", "or": r"\text{ 또는 }", ",": ", "}
    out = clauses[0]
    for connector, clause in zip(statement.connectors, clauses[1:]):
        out += words[connector] + clause
    # sympy writes a partial derivative once a constant such as a sits beside x; school math derives in one variable.
    out = out.replace(r"\partial", "d")
    # Textbooks write \int, not sympy's \int\limits, and -3\sqrt{3}, not (-3)\sqrt{3}, at the start of a product.
    # x*x written out is x \cdot x: juxtaposed, x x printed as the word "xx" (수능 20번, 2026-12-13)
    out = _SAME_LETTERS.sub(r"\1 \\cdot \1", out)
    return _textbook_negatives(out.replace(r"\int\limits", r"\int"))


_SAME_LETTERS = re.compile(r"(?<![\\\w{^_])([A-Za-z]) \1(?![\w{(_'])")
_LEADING_NEGATIVE = re.compile(r"(^|\\frac\{|\\text\{ 그리고 \}|\\text\{ 또는 \}|, |[=<>] |\\(?:ne|le|ge|approx) )\\left\(-(\d+)\\right\)(?= [^\s^_])")


_SIMPLE_LOG = re.compile(r"\\(ln|log)\{\\left\((\w+) \\right\)\}")
# sin(PQR) names an angle by its points: folded to \sin {P Q R} it read as a product of three lengths
_NAMED_ANGLE = re.compile(r"\\(sin|cos|tan)(\^\{[^{}]*\})? \{((?:[A-Z] )+[A-Z])\}")
# 6(a/b) printed as 6 \frac{a}{b} reads as the mixed number six and a over b; a written product shows its dot
_NUMBER_BEFORE_FRACTION = re.compile(r"(?<=\d) (?=\\frac\{)")


# -1 written before a letter, a function or a bracket is the sign alone: \frac{-1 \pi}{4} is -π/4 (QA 2027 수능, 미적분
# 24 and four more problems). Only before a letter, a constant, a function or a bracket: -1 \cdot 3 and -1 \le x keep it.
_UNIT_NEGATIVE = re.compile(r"(^|\\frac\{|\\text\{ 그리고 \}|\\text\{ 또는 \}|, |[=<>] |\\(?:ne|le|ge|approx) )-1 "
                            r"(?=[A-Za-z]|\\(?:pi|theta|alpha|beta|sin|cos|tan|ln|log|sqrt|frac|left|overline)(?![A-Za-z]))")


def unit_negatives(latex: str) -> str:
    """-1 as the first factor of a product opening a clause or numerator prints as the sign alone (the value stays)."""
    return _UNIT_NEGATIVE.sub(lambda m: f"{m.group(1)}-", latex)


def _textbook_negatives(latex: str) -> str:
    """\\left(-3\\right) loses its parentheses only as the first factor of a product opening a clause or numerator."""
    latex = _SIMPLE_LOG.sub(lambda m: f"\\{m.group(1)} {m.group(2)}", latex)  # fold_func_brackets skips sympy's log printer
    latex = _NAMED_ANGLE.sub(lambda m: f"\\{m.group(1)}{m.group(2) or ''}{{\\left({m.group(3).replace(' ', '')} \\right)}}",
                             latex)
    latex = _NUMBER_BEFORE_FRACTION.sub(r" \\cdot ", latex)
    return negated_terms(unit_negatives(_LEADING_NEGATIVE.sub(lambda m: f"{m.group(1)}-{m.group(2)}", latex)))


_TERM_END = re.compile(r" [-+=<>,] | \\(?:ne|le|ge|approx) |\\text\{")


def negated_terms(latex: str) -> str:
    """sympy prints a negative term after a minus with no parentheses: (a-b)-(-b) became (a - b) - - b and h-(-h)
    became h - - h (2022 CSAT review, 2026-12-13). The term keeps its sign inside parentheses: - \\left(- b\\right)."""
    out, at = [], 0
    while (start := latex.find(" - - ", at)) >= 0:
        depth, end = 0, start + 5
        while end < len(latex):
            char = latex[end]
            if char in "{(":
                depth += 1
            elif char in "})":
                depth -= 1
            elif depth == 0 and _TERM_END.match(latex, end):
                break
            end += 1
        out.append(latex[at:start] + r" - \left(- " + latex[start + 5:end] + r"\right)")
        at = end
    return "".join(out) + latex[at:]

