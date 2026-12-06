"""Bounded checks over open_math formulas. Run as a script, it reads jobs as JSON on stdin."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from open_math import MathSyntaxError, _sp, parse_statement

_TOL = 1e-9


def _number(sp, value):
    value = sp.N(value.doit(), 30)
    if value.has(sp.nan, sp.zoo) or not value.is_number:
        raise ValueError("not a finite number")
    return complex(value)


def _holds(sp, left, op, right):
    """True/False for a closed relation; None when it cannot be decided."""
    try:
        a, b = _number(sp, left), _number(sp, right)
    except (ValueError, TypeError, ZeroDivisionError, NotImplementedError):
        return None
    scale = max(1.0, abs(a), abs(b))
    if op in ("=", "!="):
        equal = abs(a - b) <= _TOL * scale
        return equal if op == "=" else not equal
    if abs(a.imag) > _TOL * scale or abs(b.imag) > _TOL * scale:
        return None
    a, b = a.real, b.real
    return {"<": a < b - _TOL * scale, "<=": a <= b + _TOL * scale,
            ">": a > b + _TOL * scale, ">=": a >= b - _TOL * scale}[op]


def _identity(sp, left, right):
    """Equality for all values of the free symbols: symbolic first, then numeric probes."""
    difference = (left - right).doit()
    try:
        if sp.simplify(difference) == 0:
            return True
    except Exception:  # noqa: BLE001, S110 - sympy simplify may fail on unsupported expressions
        pass
    symbols = sorted(difference.free_symbols, key=str)
    verdicts = []
    for probe in ("0.37", "1.29", "-0.83", "2.41", "-1.67"):
        point = {s: sp.Rational(probe) + k * sp.Rational(1, 7) for k, s in enumerate(symbols)}
        try:
            verdicts.append(abs(_number(sp, difference.subs(point))) <= 1e-8)
        except (ValueError, TypeError, ZeroDivisionError, NotImplementedError):
            continue
    if len(verdicts) >= 3:
        return all(verdicts)
    return None


APPROX_TOLERANCE = 0.03  # rounded table values such as log 2 = 0.30, log 3 = 0.48 stay within about 1%


def _approximately(sp, left, right):
    try:
        a, b = complex(sp.N(left, 15)), complex(sp.N(right, 15))
    except (TypeError, ValueError):
        return None
    if a.imag or b.imag:
        return None
    scale = max(abs(a.real), abs(b.real), 1e-12)
    return abs(a.real - b.real) <= APPROX_TOLERANCE * scale


def check_statement(text: str, mode: str = "closed") -> tuple[str, str]:
    """mode=closed: every closed relation must hold; relations with variables are 'open'.
    mode=identity: '=' relations must hold for all values of their variables."""
    sp = _sp()
    try:
        statement = parse_statement(text)
    except MathSyntaxError as error:
        return "syntax", str(error)
    if any(connector != "," for connector in statement.connectors):
        return "open", "compound statement"
    pairs = [pair for clause in statement.clauses
             for pair in zip(clause.operands, clause.ops, clause.operands[1:])]
    if not pairs:
        return "open", "no relation"
    outcome = "pass"
    for left, op, right in pairs:
        difference = left - right
        # An undefined function such as f'(1) has no free symbols but no value either.
        free = difference.free_symbols or difference.atoms(sp.core.function.AppliedUndef)
        if not free and op == "~=":
            verdict = _approximately(sp, left, right)
        elif not free:
            verdict = _holds(sp, left, op, right)
        elif mode == "identity" and op == "=":
            verdict = _identity(sp, left, right)
        else:
            outcome = "open"
            continue
        if verdict is False:
            return "fail", f"false relation: {sp.sstr(left)} {op} {sp.sstr(right)}"
        if verdict is None:
            outcome = "unchecked" if outcome == "pass" else outcome
    return outcome, ""


def solution_set(text: str, complex_domain: bool = False):
    """Solution set of a one-variable statement, or a finite set for a plain value/list answer."""
    sp = _sp()
    statement = parse_statement(text)
    relations = []
    for clause in statement.clauses:
        if not clause.ops:
            return None
        if "~=" in clause.ops:
            return None
        parts = [sp.Eq(l, r) if op == "=" else sp.Ne(l, r) if op == "!=" else
                 {"<": sp.Lt, "<=": sp.Le, ">": sp.Gt, ">=": sp.Ge}[op](l, r)
                 for l, op, r in zip(clause.operands, clause.ops, clause.operands[1:])]
        relations.append(sp.And(*parts))
    combined = relations[0]
    for connector, relation in zip(statement.connectors, relations[1:]):
        combined = sp.And(combined, relation) if connector == "and" else sp.Or(combined, relation)
    free = combined.free_symbols
    if len(free) != 1:
        return None
    if not complex_domain:
        return combined.as_set()
    variable = next(iter(free))
    sets = [sp.solveset(relation, variable, sp.S.Complexes) for relation in relations]
    if all(connector in ("or", ",") for connector in statement.connectors):
        return sp.Union(*sets)
    if all(connector == "and" for connector in statement.connectors):
        return sp.Intersection(*sets)
    return None


MAX_SYSTEM_SOLUTIONS = 12


def system_solutions(text: str, complex_domain: bool = False):
    """(variables in alphabetical order, set of value tuples) for equations in two or more variables joined by
    'and', with alternatives joined by 'or' ("x=3 and y=2 or x=-1 and y=0"); None when not such a system or when
    the solutions are not a finite set of numbers."""
    sp = _sp()
    statement = parse_statement(text)
    if any(clause.ops != ("=",) for clause in statement.clauses):
        return None
    connectors = list(statement.connectors)
    targets = [c.operands[0] for c in statement.clauses]
    if connectors and set(connectors) == {","} and all(getattr(t, "is_Symbol", False) for t in targets) \
            and len(set(targets)) == len(targets) and not any(c.operands[1].free_symbols for c in statement.clauses):
        connectors = ["and"] * len(connectors)  # "x=3, y=2" assigns different variables: one solution
    groups, current = [], [statement.clauses[0]]
    for connector, clause in zip(connectors, statement.clauses[1:]):
        if connector == "and":
            current.append(clause)
        elif connector == "or":
            groups.append(current)
            current = [clause]
        else:
            return None
    groups.append(current)
    variables = sorted(set().union(*(c.operands[0].free_symbols | c.operands[1].free_symbols
                                     for group in groups for c in group)), key=str)
    if len(variables) < 2:
        return None
    solutions = set()
    for group in groups:
        found = sp.solve([sp.Eq(c.operands[0], c.operands[1]) for c in group], variables, dict=True)
        for solution in found:
            if set(solution) != set(variables) or any(v.free_symbols for v in solution.values()):
                return None  # parametric or underdetermined
            values = tuple(sp.nsimplify(solution[v]) for v in variables)
            if not complex_domain and any(abs(complex(sp.N(v)).imag) > _TOL for v in values):
                continue
            solutions.add(values)
        if len(solutions) > MAX_SYSTEM_SOLUTIONS:
            return None
    return tuple(variables), solutions


def _tuple_solutions(text: str):
    """'(3, 2)' or '[(3, 2), (-1, 0)]' as a set of value tuples; None otherwise."""
    parts = _split_list(text) if str(text).strip().startswith("[") else [str(text)]
    found = set()
    for part in parts:
        if not _is_tuple(part):
            return None
        try:
            found.add(tuple(parse_statement(x).clauses[0].operands[0] for x in _split_list(part)))
        except MathSyntaxError:
            return None
    return found or None


def _same_values(first: set, second: set) -> bool:
    sp = _sp()
    if len(first) != len(second):
        return False
    unmatched = list(second)
    for values in first:
        match = next((other for other in unmatched if len(other) == len(values) and
                      all(_holds(sp, a, "=", b) for a, b in zip(values, other))), None)
        if match is None:
            return False
        unmatched.remove(match)
    return True


def same_system(a: str, b: str) -> bool | None:
    """Systems in several variables, or a system against tuples ordered by variable name."""
    complex_domain = any(re.search(r"\bi\b", str(t)) for t in (a, b))

    def solved(text):
        try:
            return system_solutions(text, complex_domain)
        except Exception:  # noqa: BLE001 - a list or tuple answer, or a system SymPy cannot solve
            return None
    first, second = solved(a), solved(b)
    try:
        if first is not None and second is not None:
            return first[0] == second[0] and _same_values(first[1], second[1])
        if first is None and second is None:
            return None
        system, other = (first, b) if first is not None else (second, a)
        tuples = _tuple_solutions(other)
        return None if tuples is None else _same_values(system[1], tuples)
    except Exception:  # noqa: BLE001 - comparing values can raise inside SymPy
        return None


def same_set(a: str, b: str) -> bool | None:
    sp = _sp()
    as_system = same_system(a, b)
    if as_system is not None:
        return as_system
    try:
        complex_domain = any(re.search(r"\bi\b", str(t)) for t in (a, b))
        first, second = solution_set(a, complex_domain), solution_set(b, complex_domain)
    except Exception:  # noqa: BLE001 - parsing arbitrary expressions can raise syntax/sympy errors
        return None
    if first is None or second is None:
        return None
    try:
        return sp.simplify(first.symmetric_difference(second)) == sp.S.EmptySet
    except Exception:  # noqa: BLE001 - sympy set operations can fail on complex/unsupported sets
        return None


_POINT_LABEL = re.compile(r"^\s*[A-Z](?:_?\d+|')?\s*(?=\(.*,.*\)\s*$)")


def _plain_point(text: str) -> str:
    """M(5/2, 9/2), \\left(5, 1\\right) and ((5/2, 9/2)) are the points (5/2, 9/2) and (5, 1), not products."""
    text = text.replace("\\left(", "(").replace("\\right)", ")").strip()
    while text.startswith("((") and text.endswith("))") and _balanced(text[1:-1]):
        text = text[1:-1]
    return _POINT_LABEL.sub("", text)


def _balanced(text: str) -> bool:
    depth = 0
    for char in text:
        depth += (char == "(") - (char == ")")
        if depth < 0:
            return False
    return depth == 0


_CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩"
_BOGI = "ㄱㄴㄷㄹㅁㅂ"


def _choice_marks(text: str) -> tuple[frozenset[str] | None, frozenset[str] | None]:
    """The circled choice numbers and the set of <보기> labels an answer names: 'ㄱ, ㄴ (③)' is ({③}, {ㄱ, ㄴ}) and
    '②, ④' (a problem with two correct choices) is ({②, ④}, None)."""
    circled = frozenset(char for char in text if char in _CIRCLED)
    rest = re.sub(r"[\s,()\[\]{}$·와과및]|\\[,;!]", "", "".join(char for char in text if char not in _CIRCLED))
    labels = frozenset(rest) if rest and set(rest) <= set(_BOGI) else None
    return circled or None, labels


def _choice_value(text: str) -> str | None:
    """The value written beside a circled choice ('③ x=-2', '③ (x=-2)'), or None when there is none."""
    rest = re.sub(f"[{_CIRCLED}]", " ", text).strip()
    rest = re.sub(r"^[\s,:=번]+", "", rest)
    if rest.startswith("(") and rest.endswith(")") and _balanced(rest[1:-1]):
        rest = rest[1:-1].strip()
    return rest if rest and not set(re.sub(r"[\s,]", "", rest)) <= set(_BOGI) else None


def _same_choice(a: str, b: str) -> bool | None:
    """Choice answers compare by choice numbers (a set, for a problem with several correct choices) or by <보기>
    labels; the math comparison cannot read either, and both sides of a <보기> problem answered ③ yet it was
    withheld as not comparable (2026-10-25)."""
    (circled_a, labels_a), (circled_b, labels_b) = _choice_marks(a), _choice_marks(b)
    if circled_a and circled_b:
        return circled_a == circled_b
    if labels_a and labels_b:
        return labels_a == labels_b
    # One side names the choice of a <보기> problem with its labels (⑤ ㄱ, ㄴ, ㄷ) and the other only says 5: in a
    # problem answered by picking statements, a bare 1-5 can only be the choice number. A verified explanation
    # was withheld as "not comparable" this way (QA 2026-11-16). Without the labels a bare number stays a value.
    for (circled, labels), other in (((circled_a, labels_a), b), ((circled_b, labels_b), a)):
        bare = re.fullmatch(r"\s*\$?\s*([1-5])\s*번?\s*\$?\s*", other)
        if circled and len(circled) == 1 and labels and bare:
            return _CIRCLED.index(next(iter(circled))) + 1 == int(bare.group(1))
    # One side names a choice with its value (③ x=-2) and the other gives the value only (x=-2): the values are
    # compared. A choice number alone against a value stays not comparable.
    for circled, text, other in ((circled_a, a, b), (circled_b, b, a)):
        if circled and len(circled) == 1:
            value = _choice_value(text)
            if value is not None:
                return same_answer(value, other)
    return None


def same_answer(a: str, b: str) -> bool | None:
    """Compare final answers: solution statements by set, values by numeric equality, lists as multisets."""
    choice = _same_choice(a, b)
    if choice is not None:
        return choice
    sp = _sp()
    a, b = _plain_point(a), _plain_point(b)
    as_set = same_set(a, b)
    if as_set is not None:
        return as_set
    if _is_tuple(a) or _is_tuple(b):  # points and vectors are ordered
        pair = [_split_list(a), _split_list(b)]
        if len(pair[0]) != len(pair[1]):
            return False
        try:
            return all(_holds(sp, parse_statement(x).clauses[0].operands[0], "=",
                              parse_statement(y).clauses[0].operands[0]) for x, y in zip(*pair))
        except MathSyntaxError:
            return None
    values = [_values(a), _values(b)]
    if None in values or len(values[0]) != len(values[1]):
        return None
    unmatched = list(values[1])
    undecided = False
    for value in values[0]:
        match = None
        for other in unmatched:
            # A function answer such as 5-4*cos(theta) is compared for all values of its variable.
            same = (_identity(sp, value, other) if value.free_symbols or other.free_symbols
                    else _holds(sp, value, "=", other))
            if same:
                match = other
                break
            undecided = undecided or same is None
        if match is None:
            return None if undecided else False
        unmatched.remove(match)
    return True


def _values(text: str):
    """'x=2 or x=3', '[2, 3]' and '2' all become value lists; anything else is None."""
    try:
        statements = [parse_statement(part) for part in _split_list(text)]
    except MathSyntaxError:
        return None
    values = []
    for statement in statements:
        if any(connector != "or" for connector in statement.connectors):
            return None
        for clause in statement.clauses:
            if not clause.ops:
                values.append(clause.operands[0])
            elif clause.ops == ("=",) and getattr(clause.operands[0], "is_Symbol", False):
                values.append(clause.operands[1])
            else:
                return None
    return values


def _is_tuple(text) -> bool:
    text = str(text).strip()
    return text.startswith("(") and text.endswith(")") and len(_split_list(text[1:-1])) > 1


def _split_list(text: str) -> list[str]:
    text = str(text).strip()
    if text.startswith("[") and text.endswith("]") or _is_tuple(text):
        text = text[1:-1]
    depth, parts, current = 0, [], ""
    for char in text:
        depth += char == "("
        depth -= char == ")"
        if char == "," and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += char
    return [part.strip() for part in parts + [current] if part.strip()]



def in_domain(relation: str, answer: str) -> bool | None:
    """Whether every real answer value keeps the problem's own relation defined: no zero denominator, no log or
    even root of a negative. Two solvers can agree on an extraneous root; this catches it. None when the relation
    has other than one variable, or the answer is not a list of numbers."""
    sp = _sp()
    try:
        statement = parse_statement(relation)
    except MathSyntaxError:
        return None
    expressions = [operand for clause in statement.clauses for operand in clause.operands]
    symbols = set().union(*(expression.free_symbols for expression in expressions))
    if len(symbols) != 1:
        return None
    (symbol,) = symbols
    # Only an answer that names the relation's variable (x=1 or x=3) is a value of it; "find x-1" answers are not.
    try:
        clauses = [clause for part in _split_list(answer) for clause in parse_statement(part).clauses]
    except MathSyntaxError:
        return None
    if not clauses or any(clause.ops != ("=",) or clause.operands[0] != symbol for clause in clauses):
        return None
    values = [clause.operands[1] for clause in clauses]
    if any(value.free_symbols for value in values):
        return None
    for value in values:
        try:
            if abs(complex(sp.N(value)).imag) > _TOL:
                return None  # complex answers: the problem is not over the reals
            for expression in expressions:
                result = sp.N(expression.subs(symbol, value))
                if result.has(sp.zoo, sp.nan, sp.oo, -sp.oo) or abs(complex(result).imag) > _TOL:
                    return False
        except (TypeError, ValueError, ZeroDivisionError):
            return False
    return True


def _closed(sp, expr) -> bool:
    """A plain number: no letters and no unevaluated function value such as f(2)."""
    return (isinstance(expr, sp.Expr) and not expr.free_symbols
            and not expr.atoms(sp.core.function.AppliedUndef))


def _assigned(sp, statement) -> dict:
    """{name: [values]} for every 'name = number' a statement writes, chains included (h = sqrt(25) = 5)."""
    found: dict = {}
    for clause in statement.clauses:
        for left, op, right in zip(clause.operands, clause.ops, clause.operands[1:]):
            if op != "=":
                continue
            for name, value in ((left, right), (right, left)):
                if getattr(name, "is_Symbol", False) and _closed(sp, value):
                    found.setdefault(name, []).append(value)
    return found


def consistent(text: str) -> tuple[str, str]:
    """Whether the values a statement states satisfy the statement's other relations: in '2*a+1=7, a=3' the stated
    a=3 must solve 2*a+1=7, and in 'p=4, h=sqrt(9+16)=5' the chain of numbers must agree. 'pass' when every
    relation was decided and holds, 'fail' with the false relation, 'open' when nothing can be said (no stated
    value, alternatives joined by 'or', one name given two values, or a relation that keeps a letter)."""
    sp = _sp()
    try:
        statement = parse_statement(text)
    except MathSyntaxError:
        return "open", ""
    if any(connector not in (",", "and") for connector in statement.connectors):
        return "open", ""
    values = {}
    for name, found in _assigned(sp, statement).items():
        if any(_holds(sp, found[0], "=", other) is not True for other in found[1:]):
            return "open", ""  # two values for one name are alternatives or separate cases, not one statement
        values[name] = found[0]
    if not values:
        return "open", ""
    outcome, decided = "pass", 0
    for clause in statement.clauses:
        for left, op, right in zip(clause.operands, clause.ops, clause.operands[1:]):
            if any(getattr(a, "is_Symbol", False) and a in values and _closed(sp, b)
                   for a, b in ((left, right), (right, left))):
                continue  # the stated value itself
            # e = 6 names a point or a count e; read as Euler's number it is a false relation between two numbers
            if not isinstance(left, sp.Expr) or not isinstance(right, sp.Expr) or {left, right} & {sp.E, sp.I, sp.pi}:
                outcome = "open"
                continue
            a, b = left.subs(values), right.subs(values)
            if not (_closed(sp, a) and _closed(sp, b)):
                outcome = "open"
                continue
            verdict = _approximately(sp, a, b) if op == "~=" else _holds(sp, a, op, b)
            if verdict is False:
                stated = ", ".join(f"{sp.sstr(name)} = {sp.sstr(value)}" for name, value in values.items())
                return "fail", f"{sp.sstr(left)} {op} {sp.sstr(right)} is false for {stated}"
            if verdict is None:
                outcome = "open"
            else:
                decided += 1
    return (outcome if decided else "open"), ""


class _Late(Exception):
    pass


def _limited(seconds: float, call, *args):
    """call(*args), or None when it raises or runs past `seconds`. One slow solve must not cost the notes of a whole
    path; the timer needs the main thread, which the checking child process is."""
    import signal
    import threading
    timed = hasattr(signal, "setitimer") and threading.current_thread() is threading.main_thread()

    def stop(*_):
        raise _Late

    if timed:
        before = signal.signal(signal.SIGALRM, stop)
        signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        return call(*args)
    except Exception:  # noqa: BLE001 - notes are advice; whatever sympy raises means "nothing to say"
        return None
    finally:
        if timed:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, before)


MAX_ROOTS = 4


def _relation_set(sp, clauses, connectors):
    """(name, real solution set) of relations written in one name, a comma read as 'or'. None when they hold
    another name, a function value such as f(2) or an approximate sign."""
    names: set = set()
    relations = []
    for clause in clauses:
        if not clause.ops or "~=" in clause.ops or any(
                not isinstance(operand, sp.Expr) or operand.atoms(sp.core.function.AppliedUndef)
                for operand in clause.operands):
            return None
        names |= set().union(*(operand.free_symbols for operand in clause.operands))
        parts = [sp.Eq(l, r) if op == "=" else sp.Ne(l, r) if op == "!=" else
                 {"<": sp.Lt, "<=": sp.Le, ">": sp.Gt, ">=": sp.Ge}[op](l, r)
                 for l, op, r in zip(clause.operands, clause.ops, clause.operands[1:])]
        relations.append(sp.And(*parts))
    if len(names) != 1 or not relations:
        return None
    combined = relations[0]
    for connector, relation in zip(connectors, relations[1:]):
        combined = sp.And(combined, relation) if connector == "and" else sp.Or(combined, relation)
    if combined.free_symbols != names:
        return None
    return next(iter(names)), combined.as_set()


def _comma_groups(statement) -> list[tuple[tuple, tuple]]:
    """A statement cut at its commas: each part is (clauses, the and/or between them)."""
    groups, clauses, connectors = [], [statement.clauses[0]], []
    for connector, clause in zip(statement.connectors, statement.clauses[1:]):
        if connector == ",":
            groups.append((tuple(clauses), tuple(connectors)))
            clauses, connectors = [clause], []
        else:
            clauses.append(clause)
            connectors.append(connector)
    groups.append((tuple(clauses), tuple(connectors)))
    return groups


def _written(sp, text: str, value) -> bool:
    """Whether a formula, as written, holds the number `value` somewhere (the 5/4 in 4*(5/4)-1=4)."""
    statement = parse_statement(text, evaluate=False)
    for clause in statement.clauses:
        for operand in clause.operands:
            for node in sp.preorder_traversal(operand):
                if _closed(sp, node) and _holds(sp, node, "=", value) is True:
                    return True
    return False


def _plain_number(sp, text: str):
    """The number a final answer is, or None for a statement, a point, a list, a choice mark or a proof."""
    try:
        statement = parse_statement(text)
    except Exception:  # noqa: BLE001 - an answer outside the grammar is not a number
        return None
    if len(statement.clauses) != 1 or statement.clauses[0].ops:
        return None
    value = statement.clauses[0].operands[0]
    return value if _closed(sp, value) and value.is_number else None


def path_notes(steps: list, answer: str, facts: list, source: str | None = None) -> dict:
    """What a path's formulas leave unsaid, for the explanation built on them. `steps` are [id, math, claim].

    hidden: [step id, name, value] where a step's equation fixes one value of a name, no step or fact ever writes
      'name = value', the name is gone from every later step and a later formula uses the number.
    answer_hidden: the final answer is a number that no step's math or claim shows.
    narrowed: [step id, kind, dropped values] where a step keeps only some of the two to four solutions the latest
      earlier relation in the same name had (3 of the roots 2 and 3), and nothing later takes a dropped one up.
    Advice only: every rule here prefers saying nothing, and none of it passes or fails a formula."""
    sp = _sp()
    statements = []
    for _, math, _ in steps:
        try:
            statements.append(parse_statement(math) if str(math).strip() else None)
        except Exception:  # noqa: BLE001 - a formula outside the grammar has its own report
            statements.append(None)
    names = [set().union(*(getattr(operand, "free_symbols", set()) for clause in statement.clauses
                           for operand in clause.operands)) if statement else set() for statement in statements]
    stated: set = set()
    for text in [math for _, math, _ in steps] + [fact for fact in facts if isinstance(fact, str)]:
        try:
            stated |= set(_assigned(sp, parse_statement(text)))
        except Exception:  # noqa: BLE001, S112 - prose facts are not formulas
            continue

    hidden = []
    for index, statement in enumerate(statements):
        later = [math for _, math, _ in steps[index + 1:] if str(math).strip()]
        if statement is None or not later or len(names[index]) != 1:
            continue
        (name,) = names[index]
        if name in stated or any(name in used for used in names[index + 1:]):
            continue
        found = _limited(3.0, _relation_set, sp, statement.clauses, statement.connectors)
        if found is None or not isinstance(found[1], sp.FiniteSet) or len(found[1]) != 1:
            continue
        (value,) = tuple(found[1])
        if value.is_number and any(_limited(2.0, _written, sp, math, value) for math in later):
            hidden.append([steps[index][0], sp.sstr(name), sp.sstr(value)])

    number = _plain_number(sp, answer)
    answer_hidden = False
    if number is not None and any(statements):
        flat = re.sub(r"\s+", "", str(answer))
        plain = re.compile(rf"(?<![\d.]){re.escape(flat)}(?![\d.])")
        shown = any(plain.search(re.sub(r"\s+", "", f"{math} {claim}")) for _, math, claim in steps)
        for statement in statements:
            if shown:
                break
            shown = statement is not None and any(
                _closed(sp, operand) and _holds(sp, operand, "=", number) is True
                for clause in statement.clauses for operand in clause.operands)
        answer_hidden = not shown

    # Every relation in one name, in the order written: (step id, name, solutions, written as alternatives)
    sets = []
    try:
        first = parse_statement(source) if source else None
    except Exception:  # noqa: BLE001 - a source relation outside the grammar seeds nothing
        first = None
    for step_id, statement in [(None, first), *((step[0], statement) for step, statement in zip(steps, statements))]:
        for clauses, connectors in _comma_groups(statement) if statement is not None else []:
            found = _limited(3.0, _relation_set, sp, clauses, connectors)
            if found is not None and isinstance(found[1], sp.FiniteSet) and found[1]:
                sets.append((step_id, found[0], found[1], "or" in connectors))
    narrowed, latest = [], {}
    for index, (step_id, name, kept, _) in enumerate(sets):
        earlier, cases = latest.get(name, (None, False))
        latest[name] = (kept, sets[index][3])
        if step_id is None or earlier is None or not 2 <= len(earlier) <= MAX_ROOTS:
            continue
        try:
            dropped = [value for value in earlier if not any(_holds(sp, value, "=", other) for other in kept)]
            if not dropped or len(kept) + len(dropped) != len(earlier):
                continue  # nothing dropped, or a value the earlier relation did not have: not a narrowing
            # A dropped value that a later relation takes up again is a case being worked through, not discarded
            if any(_holds(sp, value, "=", other) for _, later_name, later, _ in sets[index + 1:]
                   if later_name == name for value in dropped for other in later):
                continue
        except Exception:  # noqa: BLE001, S112 - values sympy cannot compare say nothing
            continue
        if not any(note[0] == step_id for note in narrowed):
            narrowed.append([step_id, "case_split" if cases else "extraneous_root",
                             [sp.sstr(value) for value in dropped]])
    return {"hidden": hidden, "answer_hidden": answer_hidden, "narrowed": narrowed}


def unknowns(text: str) -> int | None:
    """Number of distinct variables in a statement; 0 for a purely numeric identity such as 2*9pi + 30pi = 48pi."""
    try:
        statement = parse_statement(text)
    except MathSyntaxError:
        return None
    free = set()
    for clause in statement.clauses:
        for operand in clause.operands:
            free |= getattr(operand, "free_symbols", set())
    return len(free)


def same_set_any(candidates: list[str], b: str) -> bool | None:
    """True when b has the same solutions as any candidate, False when it has those of none, else None. A problem
    that gives several equations (which of ①~⑤ has the smallest solution) is solved one equation at a time, and a
    step that starts on the next equation follows from that source equation, not from the step before it."""
    results = [same_set(candidate, b) for candidate in candidates]
    if any(result is True for result in results):
        return True
    return False if results and all(result is False for result in results) else None


CHECKS = {"check": check_statement, "same_set": same_set, "same_set_any": same_set_any, "same_answer": same_answer, "in_domain": in_domain,
          "unknowns": unknowns, "consistent": consistent, "path_notes": path_notes}


def _run(jobs):
    results = []
    for name, args in jobs:
        try:
            results.append(CHECKS[name](*args))
        except Exception as error:  # noqa: BLE001 - broken check is handled as unchecked
            results.append(["unchecked", type(error).__name__])
    return results


def bounded(jobs: list[tuple[str, tuple]], timeout: float = 20.0) -> list | None:
    """SymPy can hang on adversarial input, so checks run in a killable child process.
    Returns None when the batch times out or the child fails."""
    try:
        done = subprocess.run([sys.executable, str(Path(__file__).resolve())], input=json.dumps(jobs),
                              capture_output=True, text=True, timeout=timeout, cwd=Path(__file__).parent, check=False)
    except subprocess.TimeoutExpired:
        return None
    if done.returncode != 0:
        return None
    return json.loads(done.stdout)


if __name__ == "__main__":
    print(json.dumps(_run(json.load(sys.stdin)), default=str))
