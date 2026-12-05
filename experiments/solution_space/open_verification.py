"""Open-curriculum path checks: CAS where formulas allow, independent answer agreement otherwise.

Levels: "cross_checked" (no contradiction and the final answer matches an independent solution),
"needs_review" (no contradiction found, agreement unavailable), "contradiction" (a check failed).
"""
from __future__ import annotations

import itertools
import re
from collections.abc import Mapping

import sympy
from contracts import CheckReport, ExtractedFacts, GeneratedPath, canonical_json
from method_names import ROUTINE_MOVE
from open_checks import bounded
from open_math import OPEN_GRAMMAR, MathSyntaxError, parse_statement

OPEN_VERSION = "open-v1"
STEP_KINDS = ("identity", "transform", "reasoning")
# Judged 2027-09 (v5, twice): terms and routes a Korean high-school textbook does not teach, each with the route it
# does. Shared by the explore contract and the narration instructions, both in the cached static context.
CURRICULUM_TERMS = ("Terms and routes outside the textbook and what to use instead: 법선 → 접선에 수직인 직선; a "
                    "coordinate (shoelace, 신발끈) area formula → a base and height read off the figure; 홀수 차수의 "
                    "근 → 부호가 바뀌는 근 (단근, 삼중근); the variance of a sum of independent trials by adding "
                    "variances → V(X̄)=σ²/n for the sample mean (V(S)=V(nX̄)=n²·σ²/n) or the binomial distribution.")

OPEN_CONTRACT = {
    "version": OPEN_VERSION,
    "grammar": OPEN_GRAMMAR,
    "step_math": "Each step's math is one formula in the grammar, or '' for a purely verbal step. Show the "
                 "computation itself (sqrt((3-1)^2+(4-0)^2)=sqrt(20)), never only its result (5=5). A step that "
                 "finds a value writes the value where its math ends: the equation, a comma, the value "
                 "(2*a+1=7, a=3), or a computation that ends in it (a=(7-1)/2=3). Never give only an identity that "
                 "confirms the value (2*3+1=7): a value that is in no step's math is shown nowhere in the "
                 "explanation, and neither is a final answer that no step's math ends in. When a root or a case "
                 "is discarded, the math ends with what is kept (x^2-5*x+6=0, x=3) and the claim says why the "
                 "other one is dropped. "
                 # Judged 2027-09 (v5): key values (a part of an integral, counts after two trials, a derivative at a
                 # root) were stated only in a claim, and a formula with words in it was not printed at all
                 "Every value a step introduces or a later step uses (an integral over part of the interval, a count "
                 "after some trials, a derivative at a point) is computed in some step's math, not only named in "
                 "its claim. Math holds no words: write a substitution as its own relation (x=0, y=4). A claim "
                 "that asserts a condition (a root is shared, a point lies on a line) says why it holds. "
                 + CURRICULUM_TERMS,
    "check_kinds": {
        "identity": "math is true as written for every value of its letters: a numeric evaluation "
                    "(3^2-4*2*(-2)=25) or an algebraic/calculus identity ((x+1)^2=x^2+2x+1, diff(x^3,x)=3x^2). "
                    "Checked by CAS, which reads every name as a free letter. So never identity for an equation "
                    "set up from a condition or true only at its solution (2*a+1=7, k-4=0, a_5=12, r=1/3), nor "
                    "for a relation that leans on what a name stands for (a_9-a_4=5*d, E(X)=3, cos(B)=1/3): "
                    "those are found false.",
        "transform": "math is an equation/inequality in one variable with exactly the same solutions as the "
                     "previous step's math (2x+3=11 then 2x=8, or then 2x=8, x=4). Checked by CAS. Use it for "
                     "an equation that follows from the previous step's math.",
        "reasoning": "anything else: an equation set up from a condition of the problem, a relation between "
                     "named quantities (a_n, E(X), a length), discarding a root or a case, case analysis, "
                     "conclusions, proofs, geometric facts. Not auto-checked, except that a value written after "
                     "its equation (2*a+1=7, a=3) must satisfy it.",
    },
    "final_answer": "A string in the grammar: a value (7/2), solutions (x=2 or x=3, x<-1 or x>3), an ordered "
                    "point or vector ((3, 7/2)), or 'proof' when the task is a proof. For a multiple-choice "
                    "problem (choices ①~⑤), write the circled number of the correct choice, then its value when "
                    "it has one (③ x=-2); when the problem says several choices are correct, write every one "
                    "(②, ④).",
    "facts": "source_fact_ids must be ids of extracted facts the step uses; cite at least one.",
    "parameters": "Use {} for check parameters; the previous step's math is taken from the path itself.",
}


def answer_text(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "[" + ", ".join(answer_text(item) for item in value) + "]"
    return canonical_json(value)


_CHOICE_LABELS = "①②③④⑤"
_CHOICE = re.compile(f"([{_CHOICE_LABELS}])([^{_CHOICE_LABELS}\n]*)")


def printed_choices(problem_text: str) -> list[tuple[str, str]]:
    """The problem's choices as (label, text), when it prints ① to ⑤ once, in order; otherwise nothing."""
    found = [(label, text.strip()) for label, text in _CHOICE.findall(problem_text)]
    return found if [label for label, _ in found] == list(_CHOICE_LABELS) else []


def choice_for(problem_text: str, answer: str, run=None) -> str | None:
    """The circled number of the one printed choice whose value is `answer`, for an answer written without its
    number: one multiple-choice answer in fifteen came back as the bare value, right and yet not what the answer
    sheet says (measured 2026-12-04). None when the answer already names a choice, when a choice is not a value
    the checks can read (a figure, <보기> labels, a sentence), or when not exactly one choice equals the answer."""
    from latex_input import latex_to_open
    if not isinstance(answer, str) or not answer.strip() or re.search("[①-⑩]", answer):
        return None
    values = []
    for label, text in printed_choices(problem_text):
        value = latex_to_open(text.replace("$", " ").strip()) if text else None
        if not value:
            return None
        values.append((label, value))
    if not values:
        return None
    results = (run or bounded)([["same_answer", [answer, value]] for _, value in values])
    if results is None:
        return None
    equal = [label for (label, _), result in zip(values, results) if result is True]
    return equal[0] if len(equal) == 1 else None


def number_choices(output: dict, problem_text: str, run=None) -> list[str]:
    """Writes the choice number in front of each path's final answer that lacks it (in place), and returns one
    line per path whose multiple-choice answer still names no choice."""
    if not printed_choices(problem_text):
        return []
    left = []
    for path in output.get("paths") if isinstance(output.get("paths"), list) else []:
        answer = path.get("final_answer") if isinstance(path, dict) else None
        if not isinstance(answer, str) or answer.strip().lower() == "proof" or re.search("[①-⑩]", answer):
            continue
        label = choice_for(problem_text, answer, run)
        if label:
            path["final_answer"] = f"{label} {answer.strip()}"
        else:
            left.append(f"{path.get('id')}: the problem is multiple choice (① to ⑤) and final_answer names no "
                        f"choice; write the circled number of the correct choice, then its value")
    return left


def normalize_moves(output: dict, vocabulary: Mapping[str, str] | None = None) -> dict:
    """Moves are bookkeeping the verifier can derive; never reject a path for listing them differently.

    With a vocabulary (the open path: catalog id or Korean name -> id) each step's move is rewritten to its catalog
    id, and a move the catalog does not know becomes routine_calculation: teacher preferences and the style screen
    key on catalog ids, and the model's own wording must never cost a path. The verifier ignores moves entirely."""
    for path in output.get("paths", []) if isinstance(output, dict) else []:
        if isinstance(path, dict) and isinstance(path.get("steps"), list):
            if vocabulary is not None:
                for step in path["steps"]:
                    if isinstance(step, dict) and isinstance(step.get("move"), str):
                        step["move"] = vocabulary.get(step["move"].strip(), ROUTINE_MOVE)
            moves = [s.get("move") for s in path["steps"] if isinstance(s, dict)]
            if all(isinstance(m, str) and m for m in moves):
                path["moves"] = list(dict.fromkeys(moves))
    return output


SINGLE_CHECK_TIMEOUT = 8.0
TIMED_OUT = object()  # a check that did not finish when asked on its own
VALUE_HOLDS = "The value the step states satisfies the step's own formula (CAS)"
NOTES_TIMEOUT = 20.0


# A relation stated in the problem, with something on both sides: =, <, >, ≤, ≥, ≠ (or their LaTeX names).
# "f(x) is defined on all real numbers" states none and may go uncited, and so may a bare "=" the extractor split
# from its expression; "x > 0" must be used.
_RELATION = re.compile(r"\S\s*(?:[=<>≤≥≠]|\\(?:le|ge|leq|geq|lt|gt|neq|ne)\b)\s*\S")


def unused_conditions(facts: ExtractedFacts, path: GeneratedPath) -> list:
    """The relations the problem states that no step cites. An exam problem uses every condition it gives: a path
    that leaves one out has read the problem wrongly. In the 2026-11-26 hard-set eval, a condition run together with
    the question was read as one identity, the answer came out without two of the given conditions, the independent
    solution made the same reading, and the wrong answer was released as cross-checked. Not a failure: setup facts
    (a start at t=0, y=f(x), a > 0) also go uncited in correct solutions (about 4% of 480 production paths). The
    explore stage asks once for a re-read, and a path released with one goes to the teacher to compare (pipeline)."""
    if answer_text(path.final_answer).strip().lower() == "proof":
        return []
    cited = {fact_id for step in path.steps for check in step.checks for fact_id in check.source_fact_ids}
    return [fact for fact in facts.facts
            if fact.origin == "explicit_text" and fact.id not in cited and _RELATION.search(str(fact.value))]


def verify_open_path(facts: ExtractedFacts, path: GeneratedPath, independent_answer: str | None,
                     unshown: list[str] | None = None) -> tuple[list[CheckReport], str]:
    """Reports and level for one path. Two things are recorded besides: a step that drops a root or a case gets a
    trap marked confirmed on the path (path.traps), and `unshown`, when given, receives one repair sentence per
    value the path finds but never writes. Neither changes a report or the level."""
    reports: list[CheckReport] = []

    def report(target, kind, status, evidence):
        reports.append(CheckReport(target, kind, status, evidence, OPEN_VERSION))

    fact_ids = {fact.id for fact in facts.facts}
    sources = _source_relations(facts)
    jobs, owners, previous = [], [], (sources[0] if sources else None)

    def follows(math: str) -> list:
        # A problem that gives several relations (which of ①~⑤ has the smallest solution) is solved one relation
        # at a time: a step may start on the next given relation instead of following the step before it. The
        # first relation alone seeded every check, so solving ② was "Solutions differ" from ① (QA 2026-11-24).
        others = [source for source in sources if source != previous] if len(sources) > 1 else []
        return ["same_set_any", [[previous, *others], math]] if others else ["same_set", [previous, math]]
    for step in path.steps:
        math = step.math.strip()
        if not step.checks:
            report(step.id, "coverage", "unsupported", "Step has no check")
        for check in step.checks:
            if not check.source_fact_ids or not set(check.source_fact_ids) <= fact_ids:
                report(step.id, "sources", "fail", f"Cite existing fact ids from {sorted(fact_ids)}")
            elif check.kind not in STEP_KINDS:
                report(step.id, check.kind, "fail", f"Check kind must be one of {list(STEP_KINDS)}")
            elif check.kind == "reasoning" or not math:
                report(step.id, check.kind, "unsupported", "Verbal reasoning is not auto-checked")
            elif check.kind == "identity":
                jobs.append(["check", [math, "identity"]])
                owners.append((step.id, "identity", math))
                if previous is not None and re.search(r"[A-Za-z]", math):
                    # Models keep labelling an equation in the unknown (d^2 = 13, (v+1)^2 = 0) as identity. Such a step
                    # is read as a transform too, and passes when it has the same solutions as the step before it.
                    jobs.append(follows(math))
                    owners.append((step.id, "identity_as_transform"))
            elif previous is None:
                report(step.id, "transform", "unsupported", "No earlier relation to compare with")
            else:
                jobs.append(follows(math))
                owners.append((step.id, "transform"))
        if math:
            # Whatever the step is labelled, a value it states must satisfy the relations written beside it
            # (2*a+1=7, a=3): the form steps are asked to end in was otherwise unchecked under "reasoning".
            jobs.append(["consistent", [math]])
            owners.append((step.id, "value"))
        # The relation being solved moves forward with the step, except through an identity step: x^2-4x+4=(x-2)^2
        # rewrites an expression and is true for every x, so the next step's (x-2)^2<=0 must be compared with the
        # relation before it, not with the identity (a Sonnet path was rejected this way, 2026-10-21)
        if math and not any(check.kind == "identity" for check in step.checks):
            previous = math
    answer = answer_text(path.final_answer)
    if independent_answer and answer.strip().lower() != "proof":
        jobs.append(["same_answer", [answer, independent_answer]])
        owners.append((path.id, "independent_answer"))
    # A choice answer (③ x=-2) may hold the value of any given relation, not the first one's
    source = None if re.search("[①-⑩]", answer) and len(sources) > 1 else (sources[0] if sources else None)
    if source and answer.strip().lower() != "proof":
        jobs.append(["in_domain", [source, answer]])
        owners.append((path.id, "domain"))
    results = bounded(jobs) if jobs else []
    if results is None and len(jobs) > 1:
        # One slow integral timed the whole batch out and every check of a correct path became "timed out"
        # (QA 2026-11-16): ask again one check at a time, so only the slow ones stay undecided.
        singles = [bounded([job], timeout=SINGLE_CHECK_TIMEOUT) for job in jobs]
        if any(single is not None for single in singles):
            results = [single[0] if single is not None else TIMED_OUT for single in singles]
    if results is None:
        for target, kind, *_ in owners:
            if kind != "value":  # an extra check on top of the step's own; its timeout adds nothing to say
                report(target, kind, "unsupported", "Check timed out")
    else:
        for (target, kind, *extra), result in zip(owners, results):
            if result is TIMED_OUT:
                if kind != "value":
                    report(target, kind, "unsupported", "Check timed out")
                continue
            if kind == "domain" and result is None:
                continue  # not a single-variable equation with numeric answers; nothing to say
            if kind == "value":
                outcome = result[0] if isinstance(result, (list, tuple)) and result else None
                if outcome == "fail":
                    report(target, kind, "fail", f"The value the step states does not satisfy the step's own "
                                                 f"formula: {result[1]}")
                elif outcome == "pass":
                    # Every relation of the step was decided and holds for the stated value. A step labelled
                    # identity whose equation is true only at that value (2*a+1=7, a=3) was reported as a false
                    # identity; it is exactly as checked as the same step labelled reasoning, so that report
                    # is replaced. A false relation anywhere in the step is a "fail" above, never a pass.
                    reports[:] = [r for r in reports if not (r.target == target and r.kind == "identity"
                                                             and r.status == "fail"
                                                             and r.evidence.startswith("Formula is false"))]
                    report(target, kind, "pass", VALUE_HOLDS)
                continue
            if kind == "identity" and result[0] == "fail" and _assigns_value(extra[0]):
                # r = 3 or S = 48*pi names a value; it is a definition the CAS cannot judge, and the final answer is
                # checked independently (models label such steps identity, 2026-10-21)
                report(target, kind, "unsupported", "A value assignment is not auto-checked")
                continue
            if kind == "identity" and result[0] == "fail" and _point_names_only(extra[0]):
                report(target, kind, "unsupported", "A relation between lengths in the figure is not auto-checked")
                continue
            if kind == "identity_as_transform":
                last = reports[-1] if reports else None
                if result is True and last is not None and (last.target, last.kind, last.status) == (target, "identity", "fail"):
                    reports[-1] = CheckReport(target, "transform", "pass",
                                              "Same solutions as the previous step (CAS); the check was labelled identity",
                                              OPEN_VERSION)
                continue
            report(target, kind, *_status(kind, result))
    _note_path(facts, path, answer, reports, unshown)
    if any(r.status == "fail" for r in reports):
        return reports, "contradiction"
    agreed = any(r.kind == "independent_answer" and r.status == "pass" for r in reports)
    return reports, "cross_checked" if agreed else "needs_review"


DROPPED = "Solutions differ from the previous step's math: {values} is missing here. If it is discarded on purpose, " \
          "label this step reasoning and give the reason in the claim"


def _note_path(facts: ExtractedFacts, path: GeneratedPath, answer: str, reports: list[CheckReport],
               unshown: list[str] | None) -> None:
    """What the path's formulas leave unsaid (open_checks.path_notes), in its own bounded run so that a slow solve
    here cannot time out the checks above. Nothing here turns a report into a pass."""
    # Only the checker confirms a trap: a flag that came in with the path is dropped, and a trap this function added
    # on an earlier grading of the same path is added again below if it still holds.
    path.traps[:] = [{key: value for key, value in trap.items() if key != "confirmed"} for trap in path.traps
                     if not (trap.get("confirmed") and not trap.get("note"))]
    if answer.strip().lower() == "proof" or not any(step.math.strip() for step in path.steps):
        return
    done = bounded([["path_notes", [[[step.id, step.math, step.claim] for step in path.steps], answer,
                                    [fact.value for fact in facts.facts if isinstance(fact.value, str)],
                                    _source_relation(facts)]]], NOTES_TIMEOUT)
    notes = done[0] if done and isinstance(done[0], dict) else {}
    for step_id, kind, dropped in notes.get("narrowed", []):
        # A root or a case dropped at this step: the explanation must say why (the trap's note, or its own words)
        at_step = [trap for trap in path.traps if trap["step_id"] == step_id]
        for trap in at_step:
            trap["confirmed"] = True
        if not at_step:
            path.traps.append({"step_id": step_id, "kind": kind, "note": "", "confirmed": True})
        for index, found in enumerate(reports):
            if (found.target, found.kind, found.status) == (step_id, "transform", "fail") and dropped:
                reports[index] = CheckReport(step_id, "transform", "fail",
                                             DROPPED.format(values=", ".join(dropped)), OPEN_VERSION)
    if unshown is None:
        return
    for step_id, name, value in notes.get("hidden", []):
        unshown.append(f"{path.id}/{step_id}: this step finds {name} = {value}, but no step's math writes it and a "
                       f"later step uses the number; end this step's math with the value (..., {name} = {value}), "
                       "keeping the computation")
    if notes.get("answer_hidden"):
        unshown.append(f"{path.id}: the final answer {answer} is in no step's math; end the math of the step that "
                       "finds it with that value, keeping the computation")


def _assigns_value(math: str) -> bool:
    """A value statement: a name equal to a number (r = 3, S = 48*pi, AB = sqrt(13)), or an expression in letters equal
    to a chain of numbers that agree (AB^2 = 2^2 + 3^2 = 13, E(2X+1) = 2*14 + 1 = 29, |a-2b| = sqrt(28) = 2*sqrt(7)).
    Segment names and E(X) parse as products of letters, so these were labelled identity and failed as false
    identities in 5 of 9 explore rejections (2026-10-22). The numbers in a chain are still compared, and a scaled
    letter (2*r = 7) is not a name, so a wrong value there still fails."""
    try:
        statement = parse_statement(math)
    except MathSyntaxError:
        return False
    if len(statement.clauses) != 1 or set(statement.clauses[0].ops) != {"="}:
        return False
    left, *numbers = statement.clauses[0].operands

    def letters(expr):
        return {str(symbol) for symbol in getattr(expr, "free_symbols", {1})} - {"pi", "e"}

    # AB = 2*AM = 2*4 = 8, PF' = 10 - PF = 10 - 3 = 7: a length worked out from other lengths found or given
    # before. Only point names (capitals, primed or not) may stand in the middle; the numbers still have to agree.
    # Both were refused as false identities and cost an explore repair each (live run I, 2026-12-06).
    named = [n for n in numbers if letters(n)]
    if named and numbers[:len(named)] == named and len(numbers) > len(named) and all(
            re.fullmatch(r"(?:[A-Z]'*){1,2}", name) for expr in (left, *named) for name in letters(expr)):
        numbers = numbers[len(named):]
    if not letters(left) or not numbers or any(letters(n) for n in numbers):
        return False
    if len(numbers) == 1:
        coefficient, rest = left.as_coeff_Mul()
        return coefficient == 1 and all(
            factor.is_Symbol or (factor.is_Pow and factor.base.is_Symbol and factor.exp.is_Integer)
            for factor in sympy.Mul.make_args(rest))
    try:
        return all(sympy.simplify(a - b) == 0 for a, b in itertools.pairwise(numbers))
    except (TypeError, ValueError, AttributeError):
        return False


def _point_names_only(math: str) -> bool:
    """A relation whose every letter is a point name: PQ^2 = OQ^2 - OP^2, AB/2 = 12, CN = 5. Segment names parse
    as products of their capitals, so the CAS can only call such a relation a false identity; what it states is a
    fact of the figure (Pythagoras, a midpoint), checked as reasoning is. Six of eight explore rejections in live
    run J (2026-12-06) were these. Any lowercase letter (x, a, r) keeps the formula algebra."""
    try:
        statement = parse_statement(math)
    except MathSyntaxError:
        return False
    names = {str(symbol) for clause in statement.clauses for operand in clause.operands
             for symbol in getattr(operand, "free_symbols", set())} - {"pi"}
    if not names or not all(re.fullmatch(r"(?:[A-Z]'*){1,2}", name) for name in names):
        return False
    try:  # the arithmetic between two numbers is still checked: AB/2 = 24/2 = 13 is a slip, not a figure fact
        return all(sympy.simplify(a - b) == 0 for clause in statement.clauses
                   for a, b in itertools.pairwise(clause.operands)
                   if set(clause.ops) == {"="} and not getattr(a, "free_symbols", 1) and not getattr(b, "free_symbols", 1))
    except (TypeError, ValueError, AttributeError):
        return False


def _source_relations(facts: ExtractedFacts) -> list[str]:
    """Every source condition written as a relation, in order. Catalog extractions split an equation into an
    expression normalized against zero and its relation sign (expression '(x+1)/3-(x-2)/4-1', relation '='); those
    two make the relation 'expression = 0', so the first solving step is checked too (before, it was reported as
    'no earlier relation to compare with', 2026-10-21)."""
    relations = []
    for fact in facts.facts:
        if isinstance(fact.value, str):
            try:
                if parse_statement(fact.value).clauses[0].ops:
                    relations.append(fact.value)
            except MathSyntaxError:
                continue
    if relations:
        return relations
    by_key = {fact.key: fact.value for fact in facts.facts if isinstance(fact.value, str)}
    expression, relation = by_key.get("expression"), by_key.get("relation")
    if expression and relation in ("=", "<", "<=", ">", ">=", "!="):
        candidate = f"{expression} {relation} 0"
        try:
            if parse_statement(candidate).clauses[0].ops:
                return [candidate]
        except MathSyntaxError:
            return []
    return []


def _source_relation(facts: ExtractedFacts) -> str | None:
    """The first source relation; it seeds transform checks and the domain check."""
    relations = _source_relations(facts)
    return relations[0] if relations else None


EXTRANEOUS = ("Answer makes the problem's expression undefined (zero denominator, or log or root of a negative); "
              "it is an extraneous root")


def _has_letter(detail) -> bool:
    """A false 'identity' with a variable in it (x + 10 = 12) is usually a mislabelled equation."""
    text = str(detail).split("false relation:", 1)[-1]
    return any(word not in ("sqrt", "pi", "sin", "cos", "tan", "log", "exp") for word in re.findall(r"[A-Za-z]+", text))


def _status(kind: str, result) -> tuple[str, str]:
    if kind == "identity":
        outcome, detail = result
        # 42 of 62 explore rejections in the 2026-11-15 QA were this mislabel. The old hint sent every one of them
        # to "transform", which is right only for an equation that follows from the previous step's math.
        hint = (" (identity means true for every value of its letters. An equation set up from a condition, true "
                "only at its solution, or leaning on what a name stands for is a reasoning check; it is a transform "
                "check only when it has the same solutions as the previous step's math. Keep the math and change "
                "the check kind)") if _has_letter(detail) else ""
        return {"pass": ("pass", "Formula holds (CAS)"),
                "fail": ("fail", f"Formula is false: {detail}{hint}"),
                "syntax": ("fail", f"Formula is outside the grammar: {detail}")}.get(
            outcome, ("unsupported", f"Formula could not be decided ({outcome})"))
    if kind == "domain":
        return {True: ("pass", "Answer keeps the problem's expressions defined"),
                False: ("fail", EXTRANEOUS)}[result]
    if kind == "transform":
        return {True: ("pass", "Same solutions as the previous step (CAS)"),
                False: ("fail", "Solutions differ from the previous step's math")}.get(
            result, ("unsupported", "Solution sets could not be compared"))
    return {True: ("pass", "Final answer matches an independent solution"),
            False: ("fail", "Final answer disagrees with an independent solution; recheck the computation")}.get(
        result, ("unsupported", "Final answer could not be compared"))
