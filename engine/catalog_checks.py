"""Per-step math checks and the verify_path entry point."""
from __future__ import annotations

import re

from catalog_contract import METHODS, PROBLEM_METHODS
from catalog_parser import (
    InvalidMath,
    UnsupportedMath,
    _equal,
    _sympy,
    parse_expression,
)
from catalog_problem import (
    _Problem,
    _problem,
    _read_answer,
    _relation,
    _same_answer,
    _statement,
)
from contracts import CheckReport, ExtractedFacts, GeneratedPath

# A digit that is part of a name (F_1, x_{2}, the point O_2) is no numerical claim: the no-digits rule made writers
# paraphrase subscripted names (2022 수능 dogfood, 2026-12-13)
_NAME_DIGITS = re.compile(r"[A-Za-z]_(?:\{\d+\}|\d+)")

PREMISES = frozenset({"right_angle", "similar"})


def _checked_subject(check, math: str, premises: frozenset[str] = frozenset()) -> str:
    """What a check is judged on: the step's math, or the premise or answer its parameters name. A premise is named
    by a parameter whose value is the premise ({"math": "right_angle"}, {"statement": "right_angle"}) or whose key is
    ({"similar": true}); a premise check that names none, on a problem with one premise (`premises`), is about that
    one (live run K, 2026-12-06)."""
    parameters = check.parameters if isinstance(check.parameters, dict) else {}
    if check.kind == "premise" and math not in PREMISES:
        named = next((value for value in parameters.values() if isinstance(value, str) and value in PREMISES), None)
        named = named or next((key for key, value in parameters.items() if key in PREMISES and value in (True, "true")),
                              None)
        if named is None and not parameters and len(premises) == 1:
            (named,) = premises
        return named or math
    if check.kind == "answer" and isinstance(parameters.get("answer"), str):
        return parameters["answer"]
    return math


def _check_math(kind: str, math: str, problem: _Problem):
    sp = _sympy()
    if kind == "discriminant":
        if problem.expression is None or problem.kind not in {"quadratic_equation", "quadratic_inequality", "vertex"}:
            raise UnsupportedMath("Discriminant requires a quadratic source")
        a, b, c = sp.Poly(problem.expression, problem.variable).all_coeffs()
        expected = b ** 2 - 4 * a * c
        left, operator, right = _statement(math, problem)
        if left.free_symbols or right.free_symbols or operator != "=" or not _equal(left, right) or not _equal(right, expected):
            raise InvalidMath("Discriminant disagrees with source coefficients")
        return
    if kind == "answer":
        if not _same_answer(_read_answer(math, problem), problem.answer):
            raise InvalidMath("Step answer disagrees with source facts")
        return
    if kind == "premise":
        if math not in {"right_angle", "similar"} or math not in problem.required or problem.values[math] is not True:
            raise InvalidMath("Premise is unrelated or false")
        return
    if kind == "value":
        if isinstance(problem.answer, (sp.Set, tuple)):
            # A coordinate average or a substitution check ((-3+5)/2=1, 3*5+4=19) is closed arithmetic:
            # it is checkable on its own even though the result is not the whole answer.
            if "=" not in math:
                raise UnsupportedMath("Scalar value check is not applicable")
            left, operator, right = _statement(math, problem)
            if left.free_symbols or right.free_symbols:
                raise UnsupportedMath("Scalar value check is not applicable")
            if operator != "=" or not _equal(left, right):
                raise InvalidMath("Numeric computation is false")
            return
        if "=" in math:
            left, operator, right = _statement(math, problem)
            if operator != "=" or not _equal(left, right) or not _equal(right, problem.answer):
                raise InvalidMath("Numeric computation contradicts independent result")
        elif not _equal(parse_expression(math), problem.answer):
            raise InvalidMath("Numeric value contradicts independent result")
        return
    if kind in {"identity", "equation", "inequality"}:
        if problem.expression is None:
            raise UnsupportedMath("Algebraic check is unrelated to this problem")
        left, operator, right = _statement(math, problem)
        if kind == "identity":
            if operator != "=" or not _equal(left, right):
                raise InvalidMath("False algebraic identity")
            if not _equal(left, problem.expression) and not _equal(right, problem.expression):
                raise InvalidMath("Identity is unrelated to the source expression")
        elif kind == "equation":
            if operator != "=" or problem.kind not in {"linear_equation", "quadratic_equation"}:
                raise InvalidMath("Equation check is unrelated")
            actual = sp.solveset(left - right, problem.variable, domain=sp.S.Reals)
            if actual != problem.answer:
                raise InvalidMath("Equation transformation changes the real solution set")
        else:
            if operator not in {"<", "<=", ">", ">="} or problem.kind != "quadratic_inequality":
                raise InvalidMath("Inequality check is unrelated")
            actual = sp.solve_univariate_inequality(_relation(left, right, operator), problem.variable, relational=False)
            if actual != problem.answer:
                raise InvalidMath("Inequality transformation changes boundaries or solutions")
        return
    raise UnsupportedMath(f"Unsupported check kind: {kind}")


def verify_path(facts: ExtractedFacts, path: GeneratedPath) -> list[CheckReport]:
    """Check structure, every mathematical step, and the complete final answer.

    Supported kinds are identity/equation/inequality/value/answer/premise/discriminant.
    Parameters cannot provide an oracle or replace facts. An optional answer field
    must independently match both the source answer and the step's math.
    """
    path.verified = False
    reports: list[CheckReport] = []

    def report(target, kind, status, evidence):
        reports.append(CheckReport(target, kind, status, evidence))

    try:
        problem = _problem(facts)
    except UnsupportedMath as exc:
        report(path.id, "source", "unsupported", str(exc))
        return reports
    except (InvalidMath, TypeError, ValueError) as exc:
        report(path.id, "source", "fail", str(exc))
        return reports
    allowed = PROBLEM_METHODS[problem.kind]
    if not path.moves or any(move not in METHODS or move not in allowed for move in path.moves):
        report(path.id, "methods", "fail", "Unregistered or inapplicable path method")
    elif set(path.moves) != {step.move for step in path.steps} or not path.steps:
        report(path.id, "methods", "fail", "Path and step methods must match")
    else:
        report(path.id, "methods", "pass", "All methods are registered and applicable")
    by_id = {fact.id: fact for fact in facts.facts}
    required_ids = {fact.id for fact in facts.facts if fact.key in problem.required}
    seen: set[str] = set()
    for step in path.steps:
        if step.id in seen or not set(step.depends_on) <= seen:
            report(step.id, "dependencies", "fail", "Duplicate step or invalid dependency")
        seen.add(step.id)
        if not step.checks:
            report(step.id, "coverage", "unsupported", "Step has no independently supported check")
            continue
        for check in step.checks:
            try:
                # Each check cites the facts it uses; the path's checks together cite every required fact (below).
                # The math is checked against all the facts either way, so citing a subset loosens nothing. Asking
                # every check to cite all of them cost explore repairs on correct paths (live runs K and L,
                # 2026-12-06) and differed from the open checker (open_verification).
                if not check.source_fact_ids or not set(check.source_fact_ids) <= by_id.keys():
                    raise InvalidMath("Check source facts are missing or invented; cite the ids of the facts the "
                                      "check uses")
                # Parameters may only name what a check is about, never decide it: the premise a premise check
                # names ({"math": "right_angle"}, {"similar": true}) while the step's math is the equation it sets
                # up, and the value an answer check states. Either is then checked against the facts as if written
                # in the math. Anything else is ignored. Refusing them cost three explore repairs on correct paths
                # (live runs I and J, 2026-12-06).
                _check_math(check.kind, _checked_subject(check, step.math, PREMISES & set(problem.required)), problem)
                if check.kind == "answer" and "answer" in check.parameters and not _same_answer(
                    _read_answer(check.parameters["answer"], problem), problem.answer
                ):
                    raise InvalidMath("Check answer contradicts independent result")
                if re.search(r"[=<>]", step.claim) and step.claim.strip() != step.math.strip():
                    # Arbitrary prose containing another mathematical assertion is
                    # outside the supported grammar, so cannot silently pass.
                    try:
                        _check_math(check.kind, step.claim.strip(), problem)
                    except InvalidMath:
                        raise
                    except (UnsupportedMath, TypeError) as exc:
                        raise UnsupportedMath("Claim contains an unchecked mathematical assertion") from exc
                elif re.search(r"\d", _NAME_DIGITS.sub("", step.claim)) and step.claim.strip() != step.math.strip():
                    raise UnsupportedMath("Numerical prose claims require a separate supported mathematical statement")
                report(step.id, check.kind, "pass", "Checked against authoritative extracted facts")
            except UnsupportedMath as exc:
                report(step.id, check.kind, "unsupported", str(exc))
            except (InvalidMath, ValueError, TypeError, NotImplementedError) as exc:
                report(step.id, check.kind, "fail", str(exc))
    uncited = required_ids - {fact_id for step in path.steps for check in step.checks for fact_id in check.source_fact_ids}
    if uncited:
        report(path.id, "sources", "fail", f"No check cites the required facts {sorted(uncited)}; cite each in the "
                                           "check of the step that uses it")
    try:
        if not _same_answer(_read_answer(path.final_answer, problem), problem.answer):
            raise InvalidMath("Final answer disagrees with independently computed source answer")
        report(path.id, "final_answer", "pass", "Complete final answer independently recomputed")
    except UnsupportedMath as exc:
        report(path.id, "final_answer", "unsupported", str(exc))
    except (InvalidMath, TypeError, ValueError) as exc:
        report(path.id, "final_answer", "fail", str(exc))
    path.verified = bool(reports) and all(r.status == "pass" for r in reports)
    return reports
