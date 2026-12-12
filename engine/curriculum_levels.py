"""
Curriculum level mapping, audience density, and formula operation checking
based on the 2022 Revised Mathematics Curriculum (ADR-006).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

CURRICULUM_DIR = Path(__file__).resolve().parent / "curriculum"
MATH_2022_PATH = CURRICULUM_DIR / "math_2022.json"
PLACEMENT_2022_PATH = CURRICULUM_DIR / "placement_2022.json"

# The semesters a problem's own content is placed in (the extract stage's estimate of a problem). 고3 is one stage:
# both curricula put their last courses there (2022 미적분Ⅱ·기하, 2015 미적분·기하).
STAGES: list[dict[str, Any]] = [
    {"id": "m1s1", "label": "중1-1", "level": 12},
    {"id": "m1s2", "label": "중1-2", "level": 13},
    {"id": "m2s1", "label": "중2-1", "level": 14},
    {"id": "m2s2", "label": "중2-2", "level": 15},
    {"id": "m3s1", "label": "중3-1", "level": 16},
    {"id": "m3s2", "label": "중3-2", "level": 17},
    {"id": "h1s1", "label": "고1-1", "level": 18},
    {"id": "h1s2", "label": "고1-2", "level": 19},
    {"id": "h2s1", "label": "고2-1", "level": 20},
    {"id": "h2s2", "label": "고2-2", "level": 21},
    {"id": "h3", "label": "고3", "level": 22},
]

# The classes a teacher picks: a semester or a whole grade (ADR-006 amendment 3). Worksheets come by semester or
# grade far more often than by course, and the 2015 and 2022 curricula name courses differently but teach nearly the
# same operations in the same grade. "lo" is the first semester explained in full; "hi" is the last semester whose
# content is allowed, always the end of the grade, so a curriculum that moved a unit by a semester is not refused.
# 고3·수능 starts at 고2-1 because a 수능 paper covers 수학Ⅰ (2015) / 대수 (2022) onward.
AUDIENCES: list[dict[str, Any]] = [
    {"id": "m1s1", "label": "중1-1", "lo": 12, "hi": 13},
    {"id": "m1s2", "label": "중1-2", "lo": 13, "hi": 13},
    {"id": "m1", "label": "중1 전체", "lo": 12, "hi": 13},
    {"id": "m2s1", "label": "중2-1", "lo": 14, "hi": 15},
    {"id": "m2s2", "label": "중2-2", "lo": 15, "hi": 15},
    {"id": "m2", "label": "중2 전체", "lo": 14, "hi": 15},
    {"id": "m3s1", "label": "중3-1", "lo": 16, "hi": 17},
    {"id": "m3s2", "label": "중3-2", "lo": 17, "hi": 17},
    {"id": "m3", "label": "중3 전체", "lo": 16, "hi": 17},
    {"id": "h1s1", "label": "고1-1", "lo": 18, "hi": 19},
    {"id": "h1s2", "label": "고1-2", "lo": 19, "hi": 19},
    {"id": "h1", "label": "고1 전체", "lo": 18, "hi": 19},
    {"id": "h2s1", "label": "고2-1", "lo": 20, "hi": 21},
    {"id": "h2s2", "label": "고2-2", "lo": 21, "hi": 21},
    {"id": "h2", "label": "고2 전체", "lo": 20, "hi": 21},
    {"id": "h3", "label": "고3·수능", "lo": 20, "hi": 22},
]

# Course ids from before amendment 3, still found in saved worksheets, solutions, run records and caches.
LEGACY_AUDIENCES: dict[str, str] = {
    "common1": "h1s1", "common2": "h1s2", "algebra": "h2s1", "calculus1": "h2s2", "probability": "h2s2",
    "calculus2": "h3", "geometry": "h3",
}

_AUDIENCE_BY_ID: dict[str, dict[str, Any]] = {item["id"]: item for item in AUDIENCES}
_STAGE_LEVEL: dict[str, int] = {item["id"]: item["level"] for item in STAGES}


def normalize_audience(audience_id: str) -> str:
    """The current id for a pre-amendment course id; any other value unchanged."""
    return LEGACY_AUDIENCES.get(audience_id, audience_id)


def audience_spec(audience_id: str) -> dict[str, Any]:
    """{id, label, lo, hi} of a target audience. "h3@21" is 고3·수능 focused on a 고2-2 problem: its own semester is
    explained in full (see focus_audience). Raises KeyError for unknown ids or a focus outside the audience."""
    base, _, focus = audience_id.partition("@")
    spec = _AUDIENCE_BY_ID[normalize_audience(base)]
    if not focus:
        return spec
    level = int(focus) if focus.isdigit() else -1
    if not spec["lo"] <= level <= spec["hi"]:
        raise KeyError(audience_id)
    return {**spec, "lo": level}


def audience_label(audience_id: str) -> str:
    try:
        return audience_spec(audience_id)["label"]
    except KeyError:
        return audience_id


def stage_level(stage_id: str) -> int:
    """School level of a problem's estimated stage. Raises KeyError for unknown ids."""
    stage_id = normalize_audience(stage_id)
    if stage_id in _STAGE_LEVEL:
        return _STAGE_LEVEL[stage_id]
    return audience_spec(stage_id)["lo"]


def focus_audience(audience_id: str, stage_id: str | None) -> str:
    """The audience as it applies to one problem: explanations are pitched at the semester the problem itself is
    taught (clamped into the audience), so a 수능 paper explains a 수학Ⅰ problem in full instead of folding it as
    learned long ago. The ceiling stays the audience's. Unknown stages leave the audience as it is."""
    spec = audience_spec(audience_id)
    try:
        level = stage_level(stage_id) if stage_id else spec["lo"]
    except KeyError:
        level = spec["lo"]
    level = min(max(level, spec["lo"]), spec["hi"])
    base = normalize_audience(audience_id.partition("@")[0])
    return base if level == _AUDIENCE_BY_ID[base]["lo"] else f"{base}@{level}"


PRIOR = "PRIOR"

OP_LEVELS: dict[str, int] = {
    "abs": 12,
    "gcd": 12,
    "lcm": 12,
    "pi": 13,
    "sqrt": 16,
    "root": 16,
    "sin": 17,
    "cos": 17,
    "tan": 17,
    "i": 18,
    "conjugate": 18,
    "re": 18,
    "im": 18,
    "factorial": 18,
    "P": 18,
    "C": 18,
    "floor": 18,
    "ceil": 18,
    "log": 20,
    "sum": 20,
    "H": 21,
    "diff": 21,
    "integrate": 21,
    "limit": 21,
    "limit_left": 21,
    "limit_right": 21,
    "oo": 21,
    "ln": 22,
    "exp": 22,
    "e": 22,
    "asin": 99,
    "acos": 99,
    "atan": 99,
}

# What each checked operation is called in an instruction, grouped as a teacher names it. A group's level is the
# checker's own (OP_LEVELS, or the level above_audience_ops gives the group's case), so what the explore instruction
# forbids and what the check rejects come from one table (ADR-016 B2). sin, cos and tan appear twice: as 삼각비 of a
# triangle (17) and, with pi, as 삼각함수 of a radian angle (20). A new operation in OP_LEVELS from 중3 on needs a
# group here (test_curriculum_levels checks it).
OP_CONCEPTS: list[tuple[str, tuple[str, ...], int]] = [
    ("the root sign sqrt, root (제곱근)", ("sqrt", "root"), 16),
    ("trigonometric ratios sin, cos, tan of a triangle's angle (삼각비)", ("sin", "cos", "tan"), 17),
    ("complex numbers i, conjugate, re, im (복소수)", ("i", "conjugate", "re", "im"), 18),
    ("factorial, permutations P, combinations C (경우의 수)", ("factorial", "P", "C"), 18),
    ("floor, ceil (가우스 기호)", ("floor", "ceil"), 18),
    ("logarithms log (로그)", ("log",), 20),
    ("trigonometric functions of radian angles, sin(pi/6) and the like (삼각함수)", ("sin", "cos", "tan"), 20),
    ("sigma sum (수열의 합)", ("sum",), 20),
    ("repeated combinations H (중복조합)", ("H",), 21),
    ("limits, derivatives and integrals: limit, diff, integrate, oo (미적분)",
     ("limit", "limit_left", "limit_right", "diff", "integrate", "oo"), 21),
    ("ln, exp and the number e (지수·로그함수의 미분)", ("ln", "exp", "e"), 22),
    ("inverse trigonometric functions asin, acos, atan (교육과정 밖)", ("asin", "acos", "atan"), 99),
]


def stage_name(level: int) -> str:
    """The semester a level is taught in (중3-2), or "outside the curriculum" past 고3."""
    return next((stage["label"] for stage in STAGES if stage["level"] == level), "outside the curriculum")


def audience_op_limits(audience_id: str) -> tuple[list[str], list[str]]:
    """What an audience may not use, and what it may use only when the problem needs it, as instruction phrases:
    the groups above the audience's ceiling, and those taught later in the grade than the problem's own semester
    (a 중3-1 problem may meet 삼각비, but its textbook solution does not reach for it)."""
    spec = audience_spec(audience_id)
    forbidden = [f"{name}, {stage_name(level)}" for name, _, level in OP_CONCEPTS if level > spec["hi"]]
    later = [f"{name}, {stage_name(level)}" for name, _, level in OP_CONCEPTS if spec["lo"] < level <= spec["hi"]]
    return forbidden, later


_EXCLUDED_PREFIXES: set[str] = {
    "2수", "4수", "6수",
    "10기수1", "10기수2",
    "12경수", "12인수", "12직수", "12수문", "12실통", "12수과",
}


def _load_curriculum_data() -> tuple[dict[str, int], list[dict[str, Any]]]:
    with open(PLACEMENT_2022_PATH, "r", encoding="utf-8") as f:
        placement = json.load(f)
    with open(MATH_2022_PATH, "r", encoding="utf-8") as f:
        math_data = json.load(f)

    elementary = placement.get("elementary", {})
    middle_units = placement.get("middle_units", {})
    courses = placement.get("courses", {})

    levels: dict[str, int] = {}
    standards: list[dict[str, Any]] = math_data.get("standards", [])

    for std in standards:
        code = std["code"]
        prefix = std.get("prefix", "")
        unit = std.get("unit")

        if prefix in elementary:
            level = elementary[prefix]["level"]
        elif prefix == "9수":
            if unit not in middle_units:
                raise ValueError(f"Unknown middle unit '{unit}' for standard '{code}'")
            grade, semester = middle_units[unit]
            school_grade = 6 + grade
            level = (school_grade - 1) * 2 + (semester - 1)
        elif prefix in courses:
            c = courses[prefix]
            level = (c["grade"] - 1) * 2 + (c["semester"] - 1)
        else:
            raise ValueError(f"Unknown prefix '{prefix}' for standard '{code}'")

        levels[code] = level

    return levels, standards


LEVELS, _RAW_STANDARDS = _load_curriculum_data()


def level_of(code: str) -> int:
    """Return the school level for a curriculum standard code.
    Raises KeyError for unknown codes.
    """
    return LEVELS[code]


def audience_level(audience_id: str) -> int:
    """The audience's reference level: the semester explained in full. Raises KeyError for unknown ids."""
    return audience_spec(audience_id)["lo"]


def audience_ceiling(audience_id: str) -> int:
    """The last level whose content the audience may use. Raises KeyError for unknown ids."""
    return audience_spec(audience_id)["hi"]


def recent_standards(audience_id: str) -> list[dict[str, str]]:
    """Return list of [{"code", "text"}] for standards from the semester before the class's first semester up to
    the ceiling, ordered by level then code.
    The list is the class's, not the problem's: "h3@22" is offered what "h3" is. Until 2026-12-13 it started at the
    problem's own semester (the focus after @), which comes from the extract stage's estimate, so one problem was
    offered different lists when the estimate changed between runs, and a 미적분 problem (h3@22) could not cite the
    대수 or 공통수학2 standard a step really used although 고3·수능 starts at 고2-1 (ADR-006 amendment 3). The
    focus still decides how fully a step is explained (density).
    Excludes elementary, basic courses (10기수1, 10기수2), and fusion/career courses
    (12경수, 12인수, 12직수, 12수문, 12실통, 12수과).
    Raises KeyError for unknown audience_id.
    """
    audience_spec(audience_id)  # an unknown id or a focus outside the class is refused as before
    base = _AUDIENCE_BY_ID[normalize_audience(audience_id.partition("@")[0])]
    L, top = base["lo"], base["hi"]
    candidates: list[dict[str, Any]] = []

    for std in _RAW_STANDARDS:
        prefix = std.get("prefix", "")
        if prefix in _EXCLUDED_PREFIXES:
            continue
        code = std["code"]
        lvl = LEVELS[code]
        if L - 1 <= lvl <= top:
            candidates.append({"code": code, "text": std["text"], "_level": lvl})

    candidates.sort(key=lambda s: (s["_level"], s["code"]))
    return [{"code": s["code"], "text": s["text"]} for s in candidates]


def density(code: str, audience_id: str) -> str:
    """Determine step explanation density for a given audience.
    Returns:
      - "full": L <= level <= ceiling
      - "brief": level == L - 1
      - "fold": level <= L - 2 or code == PRIOR
      - "above": level > ceiling
    Raises KeyError for unknown audience_id or unknown code (if code != PRIOR).
    """
    L = audience_level(audience_id)
    if code == PRIOR:
        return "fold"
    lvl = level_of(code)
    if lvl > audience_ceiling(audience_id):
        return "above"
    elif lvl >= L:
        return "full"
    elif lvl == L - 1:
        return "brief"
    else:
        return "fold"


_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]*")


def _has_root_literal_not_two(formula: str, matches: list[re.Match[str]]) -> bool:
    for m in matches:
        if m.group(0) != "root":
            continue
        end = m.end()
        rem = formula[end:]
        stripped = rem.lstrip()
        if not stripped.startswith("("):
            continue
        open_paren_idx = end + (len(rem) - len(stripped))
        depth = 0
        cur_arg: list[str] = []
        args: list[str] = []
        for i in range(open_paren_idx + 1, len(formula)):
            ch = formula[i]
            if ch in "([{":
                depth += 1
                cur_arg.append(ch)
            elif ch in ")]}":
                if depth == 0:
                    args.append("".join(cur_arg).strip())
                    break
                depth -= 1
                cur_arg.append(ch)
            elif ch == "," and depth == 0:
                args.append("".join(cur_arg).strip())
                cur_arg = []
            else:
                cur_arg.append(ch)

        if len(args) >= 2:
            second_arg = args[1]
            try:
                val = int(second_arg)
                if val != 2:
                    return True
            except ValueError:
                try:
                    fval = float(second_arg)
                    if fval != 2.0:
                        return True
                except ValueError:
                    pass
    return False


def above_audience_ops(formula: str, audience_id: str) -> list[str]:
    """Tokenize an open-grammar ASCII formula and return sorted unique names
    whose effective level is above the audience's ceiling.
    - Tokenized with r"[A-Za-z][A-Za-z0-9_]*".
    - Single letters other than e, i, C, P, H are variables.
    - 'e' and 'i' count only as standalone names.
    - C, P, H count only when directly followed by "(".
    - sin/cos/tan are level 17, but level 20 if the formula contains pi.
    - root is level 16, but level 20 if root(x, n) with literal n != 2.
    Raises KeyError for unknown audience_id.
    """
    L = audience_ceiling(audience_id)
    matches = list(_TOKEN_RE.finditer(formula))
    tokens = [m.group(0) for m in matches]
    has_pi = "pi" in tokens
    root_literal_not_two = _has_root_literal_not_two(formula, matches)

    above: set[str] = set()

    for m in matches:
        tok = m.group(0)
        if len(tok) == 1:
            if tok in ("e", "i"):
                eff_lvl = OP_LEVELS[tok]
                if eff_lvl > L:
                    above.add(tok)
            elif tok in ("C", "P", "H"):
                end = m.end()
                if end < len(formula) and formula[end] == "(":
                    eff_lvl = OP_LEVELS[tok]
                    if eff_lvl > L:
                        above.add(tok)
            continue

        if tok in OP_LEVELS:
            if tok in ("sin", "cos", "tan"):
                eff_lvl = 20 if has_pi else 17
            elif tok == "root":
                eff_lvl = 20 if root_literal_not_two else 16
            else:
                eff_lvl = OP_LEVELS[tok]

            if eff_lvl > L:
                above.add(tok)

    return sorted(above)
