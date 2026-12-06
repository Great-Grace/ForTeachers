"""Measurable features of explanation prose, learned from a teacher's edits and checked in new explanations
(ADR-016 A).

One feature is one measure of a text (the register its sentences end in, how long they run, how often they lean on
a connective). The same measure reads a teacher's edits (before and after) to propose a rule, turns an approved
rule into an instruction for the narrate stage, and checks the written explanation against it, so a rule cannot be
asked for in one way and checked in another. Adding a dimension of style is adding one feature here.

Sentences and endings are read by suffix: Korean endings are closed (…다, …니다, …요), so a suffix read decides the
register of a sentence that ends in a predicate; a sentence ending in a noun or a formula is not counted. Nothing is
sent anywhere and no model is called.
"""

from __future__ import annotations

import re
import statistics
from collections.abc import Callable
from dataclasses import dataclass

MATH = re.compile(r"\$[^$]*\$")
REGISTERS = {
    "da": "the plain -다 register (…이다, …한다, …므로), never 합니다/하세요/요",
    "hamnida": "the formal -습니다 register (…입니다, …합니다), never -다 or -요 endings",
    "haeyo": "the polite -요 register (…이에요, …해요), never -다 or -습니다 endings",
}
REGISTER_NAMES = {"da": "-다체", "hamnida": "-습니다체", "haeyo": "-요체"}
CONNECTIVES = ("따라서", "그러므로", "즉", "이때", "한편", "그런데", "또한", "그러면", "그래서")
MIN_EDITS, AGREEMENT = 5, 0.8          # ADR-012's threshold for a proposal: 5 edits, 80% one way
LENGTH_CHANGE = 0.15                   # a sentence-length edit counts when the median moves this much
CONNECTIVE_CHANGE = 0.25               # connectives per sentence that count as an edit of their own
LENGTH_RANGE = (10, 120)               # a sentence-length rule outside this is not a rule of prose


def sentences(text: str) -> list[str]:
    """The prose sentences of a text, its $...$ formulas taken out."""
    prose = MATH.sub(" ", text or "")
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|[\n\r]+", prose) if re.search(r"[가-힣]", s)]


def _shown_sentences(text: str) -> list[str]:
    """The sentences of a text as the teacher wrote them, formulas kept (what a proposal shows as its example)."""
    parts = re.split(r"(\$[^$]*\$)", text or "")
    cut = "".join(part if i % 2 else re.sub(r"(?<=[.!?])\s+|[\n\r]+", "\x00", part) for i, part in enumerate(parts))
    return [s.strip() for s in cut.split("\x00") if re.search(r"[가-힣]", s)]


def _jong(syllable: str) -> int:
    code = ord(syllable) - 0xAC00
    return code % 28 if 0 <= code < 11172 else -1


def sentence_register(sentence: str) -> str | None:
    """The register one sentence ends in, or None when it does not end in a predicate (a noun, a formula)."""
    words = re.findall(r"[가-힣]+", sentence)
    if not words:
        return None
    last = words[-1]
    if last.endswith("요"):
        return "haeyo"
    if last.endswith("니다") and len(last) >= 3 and _jong(last[-3]) == 17:  # 합니다, 입니다: a ㅂ before 니다
        return "hamnida"
    if last.endswith("다"):
        return "da"
    return None


def register(text: str) -> str | None:
    """The register most of a text's sentences end in, when at least 60% of those that have one agree."""
    found = [r for r in map(sentence_register, sentences(text)) if r]
    if not found:
        return None
    top = max(REGISTERS, key=found.count)
    return top if found.count(top) / len(found) >= 0.6 else None


def sentence_length(text: str) -> float | None:
    """The median length of a text's sentences in characters, formulas left out. Only a sentence that ends in a
    predicate counts: a fragment (a noun, a label, a formula) has no length as a sentence."""
    lengths = [len(re.sub(r"\s+", " ", s)) for s in sentences(text) if sentence_register(s)]
    return float(statistics.median(lengths)) if lengths else None


def connective_rate(text: str) -> float | None:
    """Connectives per sentence (따라서, 즉, 이때 …)."""
    found = sentences(text)
    if not found:
        return None
    return sum(1 for s in found for word in CONNECTIVES if re.match(rf"\s*{word}(?![가-힣])", s)) / len(found)


@dataclass(frozen=True)
class Edit:
    """A teacher's edit of one prose block, its formulas unchanged."""
    before: str
    after: str


@dataclass(frozen=True)
class Feature:
    name: str
    propose: Callable[[list[Edit], dict], dict | None]   # edits, current rules -> {"rule": ..., "evidence": ...}
    instruction: Callable[[object], str]                 # the rule as a narrate instruction
    problems: Callable[[str, str, object], list[str]]    # (label, text, rule) -> what breaks the rule


def _agreeing(votes: list[str]) -> tuple[str, int] | None:
    if len(votes) < MIN_EDITS:
        return None
    top = max(set(votes), key=lambda v: (votes.count(v), v))
    return (top, len(votes)) if votes.count(top) / len(votes) >= AGREEMENT else None


def _evidence(edits: list[Edit], keep: Callable[[Edit], bool]) -> list[dict]:
    """Up to two edits that show the change, each cut to its first changed sentence, its formulas kept."""
    shown = []
    for edit in edits:
        if keep(edit):
            before, after = _shown_sentences(edit.before), _shown_sentences(edit.after)
            pair = next(((b, a) for b, a in zip(before, after, strict=False) if b != a), None)
            item = {"before": pair[0][:120], "after": pair[1][:120]} if pair else None
            if item and item not in shown:
                shown.append(item)
        if len(shown) == 2:
            break
    return shown


def _propose_register(edits: list[Edit], rules: dict) -> dict | None:
    current = rules.get("register", "da")
    moved = [(edit, register(edit.before), register(edit.after)) for edit in edits]
    moved = [(edit, b, a) for edit, b, a in moved if b and a and b != a]
    agreed = _agreeing([a for _, _, a in moved])
    if agreed is None or agreed[0] == current:
        return None
    target, count = agreed
    return {"rule": target, "count": count,
            "title": f"해설 문체를 {REGISTER_NAMES[target]}로 바꿔 볼까요?",
            "detail": f"최근 문장 끝을 고친 {count}건 대부분이 {REGISTER_NAMES[target]}였어요.",
            "evidence": _evidence([e for e, _, a in moved if a == target], lambda e: True)}


def _register_problems(label: str, text: str, rule) -> list[str]:
    target = rule or "da"
    problems = []
    for sentence in sentences(text):
        if "여러분" in sentence or re.search(r"(?<![가-힣])너(?![가-힣])", sentence):
            problems.append(f"{label}: do not address the student (너, 여러분)")
            continue
        found = sentence_register(sentence)
        if found and found != target:
            problems.append(f"{label}: end every sentence in {REGISTER_NAMES[target]} ({REGISTERS[target]}); "
                            f"'…{sentence[-12:]}' ends in {REGISTER_NAMES[found]}")
    return problems


def _propose_length(edits: list[Edit], rules: dict) -> dict | None:
    votes, afters = [], []
    for edit in edits:
        before, after = sentence_length(edit.before), sentence_length(edit.after)
        if before and after and abs(after - before) / before >= LENGTH_CHANGE:
            votes.append("shorter" if after < before else "longer")
            afters.append(after)
    agreed = _agreeing(votes)
    if agreed is None:
        return None
    direction, count = agreed
    target = round(statistics.median(a for a, v in zip(afters, votes, strict=True) if v == direction))
    target = min(max(target, LENGTH_RANGE[0]), LENGTH_RANGE[1])
    rule = {"max": target} if direction == "shorter" else {"min": target}
    if rules.get("sentence_length") == rule:
        return None
    word = "짧게" if direction == "shorter" else "길게"
    return {"rule": rule, "count": count, "title": f"문장을 더 {word} 써 볼까요?",
            "detail": f"최근 수정 {count}건에서 문장 길이 중앙값이 {target}자 안팎이 되도록 {word} 고치셨어요.",
            "evidence": _evidence(edits, lambda e: (sentence_length(e.after) or 0) != (sentence_length(e.before) or 0))}


def _length_instruction(rule) -> str:
    if "max" in rule:
        return f"keep sentences short: most sentences at most about {rule['max']} Korean characters, one idea each"
    return f"write fuller sentences of about {rule['min']} Korean characters or more, joining a reason to its result"


def _length_problems(label: str, text: str, rule) -> list[str]:
    median = sentence_length(text)
    if median is None or len(sentences(text)) < 2:
        return []
    if "max" in rule and median > rule["max"] * 1.3:
        return [f"{label}: sentences run about {median:.0f} characters; keep most at about {rule['max']} or less"]
    if "min" in rule and median < rule["min"] * 0.7:
        return [f"{label}: sentences run about {median:.0f} characters; write fuller ones of about {rule['min']}"]
    return []


def _propose_connectives(edits: list[Edit], rules: dict) -> dict | None:
    votes = []
    for edit in edits:
        before, after = connective_rate(edit.before), connective_rate(edit.after)
        if before is not None and after is not None and abs(after - before) >= CONNECTIVE_CHANGE:
            votes.append("fewer" if after < before else "more")
    agreed = _agreeing(votes)
    if agreed is None or rules.get("connectives") == agreed[0]:
        return None
    direction, count = agreed
    word = "줄여" if direction == "fewer" else "늘려"
    return {"rule": direction, "count": count, "title": f"'따라서·즉' 같은 연결어를 {word} 볼까요?",
            "detail": f"최근 수정 {count}건에서 문장 첫머리의 연결어를 {word} 고치셨어요.",
            "evidence": _evidence(edits, lambda e: connective_rate(e.before) != connective_rate(e.after))}


def _connective_instruction(rule) -> str:
    if rule == "fewer":
        return "start a sentence with a connective (따라서, 즉, 이때) rarely, at most one sentence in four"
    return "join each step's sentences with a connective (따라서, 즉, 이때) where one follows from another"


def _connective_problems(label: str, text: str, rule) -> list[str]:
    rate = connective_rate(text)
    if rule == "fewer" and rate is not None and len(sentences(text)) >= 3 and rate > 0.4:
        return [f"{label}: too many sentences start with a connective (따라서, 즉, 이때); keep it to one in four"]
    return []


FEATURES: dict[str, Feature] = {
    "register": Feature("register", _propose_register, lambda rule: f"ALL Korean prose (title excepted) uses "
                        f"{REGISTERS.get(rule, REGISTERS['da'])}", _register_problems),
    "sentence_length": Feature("sentence_length", _propose_length, _length_instruction, _length_problems),
    "connectives": Feature("connectives", _propose_connectives, _connective_instruction, _connective_problems),
}


def valid_rules(rules: object) -> dict:
    """The rules a stored policy may hold; anything else is dropped (a rule is data, never an instruction)."""
    if not isinstance(rules, dict):
        return {}
    kept = {}
    if rules.get("register") in REGISTERS:
        kept["register"] = rules["register"]
    length = rules.get("sentence_length")
    if isinstance(length, dict) and len(length) == 1:
        (key, value), = length.items()
        if key in ("max", "min") and isinstance(value, int) and not isinstance(value, bool) and LENGTH_RANGE[0] <= value <= LENGTH_RANGE[1]:
            kept["sentence_length"] = {key: value}
    if rules.get("connectives") in ("fewer", "more"):
        kept["connectives"] = rules["connectives"]
    return kept


def instructions(rules: dict) -> list[str]:
    """The narrate instructions for a teacher's rules; the register always has one (plain -다 by default)."""
    rules = valid_rules(rules)
    lines = [FEATURES["register"].instruction(rules.get("register", "da"))]
    lines += [FEATURES[name].instruction(rule) for name, rule in rules.items() if name != "register"]
    return lines


def problems(label: str, text: str, rules: dict) -> list[str]:
    """Every way a written text breaks the teacher's rules (the register checked by default)."""
    rules = valid_rules(rules)
    found = FEATURES["register"].problems(label, text, rules.get("register", "da"))
    for name, rule in rules.items():
        if name != "register":
            found += FEATURES[name].problems(label, text, rule)
    return found


def same_math(before: str, after: str) -> bool:
    """Whether an edit left the formulas and numbers alone: an edit of the mathematics or a fact is not style."""
    def math(text: str) -> tuple:
        formulas = [re.sub(r"\s+", "", m) for m in MATH.findall(text or "")]
        numbers = re.findall(r"\d+(?:\.\d+)?", MATH.sub(" ", text or ""))
        return tuple(formulas), tuple(numbers)
    return math(before) == math(after)


def proposals(edits: list[Edit], rules: dict) -> list[dict]:
    """The rules a teacher's edits point to, each with its feature's name, the rule and up to two examples."""
    usable = [edit for edit in edits if edit.before.strip() and same_math(edit.before, edit.after)]
    found = []
    for name, feature in FEATURES.items():
        proposal = feature.propose(usable, valid_rules(rules))
        if proposal:
            found.append({"feature": name, **proposal})
    return found
