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
                    "근 → 부호가 바뀌는 근 (단근, 삼중근); 외적 (cross product) → a normal vector n with n·u=0 and n·v=0 for two "
                    "vectors u, v of the plane; the variance of a sum of independent trials by adding "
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
                 # 2022 수능 dogfood (2026-12-13): a normal vector "taken as a candidate" and only confirmed, a
                 # substitution t=x+1 and a counterexample's function said only in words, a foot never shown to lie
                 # on its segment
                 "A name a step brings in (t=x+1, vec(u)=(2, 4), a counterexample f(x)=x^3) is defined in that "
                 "step's math before it is used. Derive every value from the conditions: never take a candidate and "
                 "only confirm it. A point that must lie on a segment or in an interval is shown to lie there. "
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
                    "(②, ④). "
                    # 2022 수능 dogfood (2026-12-13): agents sent it bare, quoted and quoted twice. All are read
                    # (contracts.decode_wire, the crosscheck reader), so each stage is told its one form
                    "Explore's schema holds it JSON-encoded (the field's text is \"② 800\" with its quotes); the "
                    "independent solve writes it bare (② 800). The other form is read the same.",
    "facts": "source_fact_ids must be ids of extracted facts the step uses; cite at least one.",
    "parameters": "Use {} for check parameters (in the schema, the string {}); the previous step's math is taken "
                  "from the path itself.",
    "moves": "A step's move is an id of method_catalog; allowed_methods lists the ids of catalog problem types and "
             "is not used here. A move outside method_catalog is recorded as routine_calculation, never refused.",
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


# ---- quantities that appear without a formula that makes them (2022 수능 dogfood, 2026-12-13): a normal vector
# "taken as a candidate" and only confirmed, |u|^2 = 20 and u·v = -15 for vectors never written, a variable t whose
# substitution t = x+1 was said only in words. Each passed every check, since a confirmed value is true.
_PROSE_WORDS = frozenset({"of", "the", "and", "or", "is", "in", "on", "at", "to", "as", "by", "an", "be", "for",
                          "if", "its", "all", "are", "cm", "mm", "km", "kg", "log", "ln", "sin", "cos", "tan", "lim",
                          "max", "min", "exp", "abs", "vec", "dot"})
_GREEK = {"θ": "theta", "α": "alpha", "β": "beta", "γ": "gamma", "φ": "phi", "ϕ": "phi", "ω": "omega",
          "λ": "lambda", "μ": "mu", "σ": "sigma", "ρ": "rho", "τ": "tau"}
_NAME_WORDS = frozenset({"theta", "alpha", "beta", "gamma", "phi", "omega", "lambda", "lam", "mu", "sigma", "rho",
                         "tau", "pi"})
# A claim that picks a value and then only confirms it. "극값의 후보" (critical points) is ordinary and not matched
_GUESS = re.compile(r"후보를?\s*(?:먼저\s*)?(?:잡|놓|두|정하)|추측|짐작|찍어\s*보|시행착오")
# One side of a bare relation that is only a number, a fraction, a multiple of pi or a list of those: (1, 2, 2), -15
_BARE_VALUE = re.compile(r"^\s*-?\(?\s*-?[\d.]+(?:\s*\*?\s*pi)?(?:\s*/\s*[\d.]+)?(?:\s*,\s*-?[\d.]+(?:\s*/\s*[\d.]+)?)*"
                         r"\s*\)?\s*$|^\s*-?\s*pi(?:\s*/\s*\d+)?\s*$")


def _letters(text: str) -> set[str]:
    """The names a text writes: greek words, and every single letter of other words (ax is a times x). LaTeX
    commands other than greek letters are dropped, so \\overrightarrow lends no letters."""
    for sign, word in _GREEK.items():
        text = text.replace(sign, f" {word} ")
    text = re.sub(r"\\([A-Za-z]+)", lambda m: f" {m.group(1)} " if m.group(1) in _NAME_WORDS else " ", text)
    names: set[str] = set()
    for run in re.findall(r"[A-Za-z]+", text):
        if run in _NAME_WORDS:
            names.add(run)
        elif len(run) <= 3 and run.lower() not in _PROSE_WORDS:  # ax, abc; "radius of circle" lends no letters
            names |= set(run)
    return names


def _base(symbol) -> str:
    return str(symbol).split("_", 1)[0]


def underived_quantities(facts: ExtractedFacts, path: GeneratedPath, problem_text: str = "") -> list[str]:
    """One repair sentence per quantity a step brings in without the formula that makes it: a lower-case name the
    problem never writes, used before any step's math defines it from other names (a setup step may name an
    unknown), or given only a bare value; a value above ten written bare (|vec(u)|^2=20) that the problem and the
    earlier steps never show; a claim that takes a value as a candidate and only confirms it. Advice for a repair
    asked once, never a failure: a false alarm costs a call, not a solution."""
    corpus = " ".join([problem_text] + [f"{fact.value} {fact.evidence}" for fact in facts.facts])
    known = _letters(corpus)
    shown = set(re.findall(r"\d+", corpus))
    lines = []
    for step in path.steps:
        target = f"{path.id}/{step.id}"
        if _GUESS.search(step.claim):
            lines.append(f"{target}: the claim takes a value as a candidate and only confirms it; derive the value "
                         "from the conditions in this step's math, so a student can find it without knowing the answer")
        math = step.math.strip()
        if not math:
            continue
        try:
            statement = parse_statement(math)
        except MathSyntaxError:
            continue
        operands = [operand for clause in statement.clauses for operand in clause.operands]
        symbols = {s for operand in operands for s in getattr(operand, "free_symbols", set())}
        sides = math.split("=")
        bare = len(sides) == 2 and len(statement.clauses) == 1 and any(_BARE_VALUE.match(side) for side in sides)
        new = 0
        for symbol in sorted(symbols, key=str):
            name = _base(symbol)
            if name in known or not name[:1].islower():
                continue  # capitals are points, lengths and areas, checked against the figure (length_reports)
            definitions = [side for clause in statement.clauses if symbol in clause.operands
                           for side in clause.operands if side != symbol]
            if definitions and bare:
                new += 1
                lines.append(f"{target}: {symbol} is given a bare value with no computation; define it from the "
                             "problem's quantities in this step's math and compute the value")
            elif not definitions and step.role != "setup":
                new += 1
                lines.append(f"{target}: {symbol} is used before any step's math brings it in; write the relation "
                             f"that defines it ({symbol}=... for a substitution, or the equation of a setup step that "
                             "names an unknown) in that step's math")
        # A bare value beside a computation in numbers (C(9,3)=84) is a computation; beside names it is not
        if bare and not new and any(getattr(operand, "free_symbols", None) for operand in operands):
            hidden = [n for side in sides if _BARE_VALUE.match(side) for n in re.findall(r"\d+", side)
                      if int(n) > 10 and n not in shown]
            if hidden:
                lines.append(f"{target}: {math} gives {', '.join(hidden)} with no computation; show where it comes "
                             "from (the vectors or lengths written out, then the computation that ends in it)")
        known |= {_base(s) for s in symbols}
        shown |= set(re.findall(r"\d+", math))
    return lines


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
    lengths = length_reports(facts, path)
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
            if kind == "identity" and result[0] == "fail" and target in lengths:
                # AB = 2*AM = 8 and PQ^2 = OQ^2 - OP^2 read as products of capitals are false identities; read as
                # lengths of the figure they are decided against the lengths known so far (ADR-016 B1)
                report(target, kind, *lengths[target])
                continue
            if kind == "identity" and result[0] == "fail" and _assigns_value(extra[0]):
                # r = 3 or S = 48*pi names a value; it is a definition the CAS cannot judge, and the final answer is
                # checked independently (models label such steps identity, 2026-10-21)
                report(target, kind, "unsupported", "A value assignment is not auto-checked")
                continue
            if kind == "identity_as_transform":
                last = reports[-1] if reports else None
                if result is True and last is not None and (last.target, last.kind, last.status) == (target, "identity", "fail"):
                    reports[-1] = CheckReport(target, "transform", "pass",
                                              "Same solutions as the previous step (CAS); the check was labelled identity",
                                              OPEN_VERSION)
                continue
            report(target, kind, *_status(kind, result))
    # A step not labelled identity is decided on its lengths too: AM = AB/2 = 13 with AB = 24 given is a slip
    # whatever its label, and one whose lengths all agree is checked, not only "verbal reasoning"
    identities = {step.id for step in path.steps if any(check.kind == "identity" for check in step.checks)}
    for target, (status, evidence) in lengths.items():
        if target not in identities and status in ("pass", "fail"):
            report(target, "value", status, evidence)
    _note_path(facts, path, answer, reports, unshown)
    if any(r.status == "fail" for r in reports):
        return reports, "contradiction"
    agreed = any(r.kind == "independent_answer" and r.status == "pass" for r in reports)
    return reports, "cross_checked" if agreed else "needs_review"


# ---- lengths in the figure (ADR-016 B1)
# Two capitals that are both points of the figure (AB, PF') are one length, AB = BA; written as one subscripted name
# for the grammar. The lengths the problem gives and the steps find make an environment: a relation whose lengths are
# all known is decided (a slip fails), a length equal to a number is learned, and one left unknown stays unchecked.
_LENGTH = re.compile(r"(?<![A-Za-z0-9_'{])((?:[A-Z]'*){2})(?![A-Za-z0-9_'(}])")
_CAPITALS = re.compile(r"(?<![A-Za-z])((?:[A-Z]'*)+)(?![a-z])")
LENGTHS_AGREE = "The lengths agree with the lengths given and found before (the figure's own values substituted)"
LENGTH_LEARNED = "A length is found here; later steps are checked against it"
LENGTH_OPEN = "A relation between lengths the problem and earlier steps do not fix is not auto-checked"


def point_names(facts: ExtractedFacts, path: GeneratedPath | None = None) -> set[str]:
    """The points the problem names (A, B, F'), read from its facts' keys, values and quoted evidence, and from
    the path's step claims (a midpoint M the solution introduces)."""
    names: set[str] = set()
    texts = [facts.goal] + [str(part) for fact in facts.facts for part in (fact.key, fact.value, fact.evidence)]
    texts += [step.claim for step in (path.steps if path else [])]
    for text in texts:
        for run in _CAPITALS.findall(text):
            names.update(re.findall(r"[A-Z]'*", run))
    return names


def _length_name(pair: str) -> str:
    ends = sorted(re.findall(r"[A-Z]'*", pair))
    return "L_{" + "".join(end.replace("'", "1") for end in ends) + "}"


def _as_lengths(math: str, points: set[str]) -> str:
    """The formula with each two-point name written as one length symbol; with no points known, any two capitals."""
    def rewrite(match: re.Match) -> str:
        ends = re.findall(r"[A-Z]'*", match.group(1))
        return _length_name(match.group(1)) if not points or set(ends) <= points else match.group(1)
    return _LENGTH.sub(rewrite, math)


def _quantity(symbol) -> bool:
    """A length symbol, or one capital (a point's angle or an area named by a capital)."""
    return str(symbol).startswith("L_") or re.fullmatch(r"[A-Z]'*", str(symbol)) is not None


def _learn(statement_text: str, points: set[str], known: dict) -> tuple[str, str] | None:
    """Read one formula against the known lengths, learning what it fixes. None when it is not about lengths only;
    otherwise (status, evidence): fail on a slip, pass when every length in it was known and it holds, unsupported
    when it only fixes new lengths or leaves some unknown."""
    try:
        statement = parse_statement(_as_lengths(statement_text, points))
    except MathSyntaxError:
        return None
    operands = [operand for clause in statement.clauses for operand in clause.operands]
    symbols = {s for operand in operands for s in getattr(operand, "free_symbols", set())} - {sympy.pi}
    if not symbols or not all(_quantity(s) for s in symbols):
        return None
    if any(getattr(operand, "atoms", None) and operand.atoms(sympy.core.function.AppliedUndef) for operand in operands):
        return None  # E(2X+1) is an expectation, not a length
    learned = unresolved = False
    try:
        for clause in statement.clauses:
            if set(clause.ops) != {"="}:
                unresolved = True
                continue
            operands = [sympy.sympify(operand).subs(known) for operand in clause.operands]
            numbers = [operand for operand in operands if not operand.free_symbols]
            for a, b in itertools.pairwise(numbers):
                if sympy.simplify(a - b) != 0:
                    return "fail", f"Lengths disagree: {a} != {b} with the lengths known so far"
            value = numbers[0] if numbers else None
            for operand in operands:
                if not operand.free_symbols:
                    continue
                if value is None or len(operand.free_symbols) != 1:
                    unresolved = True
                    continue
                (symbol,) = operand.free_symbols
                found = [root for root in sympy.solve(sympy.Eq(operand, value), symbol)
                         if root.is_real and root.is_positive]
                if len(found) != 1:
                    unresolved = True
                    continue
                known[symbol] = found[0]
                learned = True
    except (TypeError, ValueError, AttributeError, NotImplementedError):
        return None
    if unresolved:
        return "unsupported", LENGTH_OPEN
    return ("unsupported", LENGTH_LEARNED) if learned else ("pass", LENGTHS_AGREE)


def _given_lengths(facts: ExtractedFacts, points: set[str]) -> dict:
    """Lengths the problem gives: a fact AB = 24, or a fact keyed by a two-point name with a number."""
    known: dict = {}
    for fact in facts.facts:
        key = str(fact.key).strip()
        if _LENGTH.fullmatch(key) and isinstance(fact.value, (int, float)) and not isinstance(fact.value, bool):
            known[sympy.Symbol(_length_name(key))] = sympy.nsimplify(fact.value)
        elif isinstance(fact.value, str):
            _learn(fact.value, points, known)
    return known


def length_reports(facts: ExtractedFacts, path: GeneratedPath) -> dict[str, tuple[str, str]]:
    """Each step's verdict on its lengths, steps read in order so a length found in one is known in the next."""
    points = point_names(facts, path)
    known = _given_lengths(facts, points)
    verdicts: dict[str, tuple[str, str]] = {}
    for step in path.steps:
        if step.math.strip():
            verdict = _learn(step.math, points, known)
            if verdict is not None:
                verdicts[step.id] = verdict
    return verdicts


def figure_length_notes(coords: dict[str, tuple[float, float]], path: GeneratedPath) -> list[dict]:
    """The steps whose length relations do not hold at the drawn figure's own coordinates (ADR-016 B1). Only for
    review: a figure may be drawn in another admissible position, so this never fails a step."""
    points = set(coords)
    notes = []
    for step in path.steps:
        if not step.math.strip():
            continue
        try:
            statement = parse_statement(_as_lengths(step.math, points))
        except MathSyntaxError:
            continue
        symbols = {s for clause in statement.clauses for operand in clause.operands
                   for s in getattr(operand, "free_symbols", set())} - {sympy.pi}
        if not symbols or not all(str(s).startswith("L_{") for s in symbols):
            continue
        values = {}
        for symbol in symbols:
            ends = [end.replace("1", "'") for end in re.findall(r"[A-Z]1*", str(symbol)[3:-1])]
            if len(ends) != 2 or not set(ends) <= points:
                break
            (x0, y0), (x1, y1) = coords[ends[0]], coords[ends[1]]
            values[symbol] = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
        else:
            try:
                for clause in statement.clauses:
                    if set(clause.ops) != {"="}:
                        continue
                    numbers = [float(sympy.sympify(operand).subs(values).evalf()) for operand in clause.operands]
                    off = next(((a, b) for a, b in itertools.pairwise(numbers)
                                if abs(a - b) > 1e-6 * max(1.0, abs(a), abs(b))), None)
                    if off:
                        notes.append({"step": step.id, "math": step.math,
                                      "figure": f"{off[0]:.4g} ≠ {off[1]:.4g}"})
                        break
            except (TypeError, ValueError, AttributeError):
                continue
    return notes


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
