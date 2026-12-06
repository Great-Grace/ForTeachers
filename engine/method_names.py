"""Korean names for every move a generated path may carry: the 2022 curriculum catalog (methods_2022.json, the
vocabulary of the open explore stage) plus the math-v1 catalog moves (catalog_contract.METHODS) that it does not
already contain. Standard library only, so the server can import it beside the store."""
from __future__ import annotations

import json
from functools import cache
from pathlib import Path

METHODS_2022_PATH = Path(__file__).parent / "curriculum" / "methods_2022.json"
# The bucket for a step with no named method; also where an unknown open-path move lands (open_verification)
ROUTINE_MOVE = "routine_calculation"

# catalog_contract.METHODS entries absent from methods_2022 (quadratic_formula and vertex_formula are in both).
# Where the curriculum catalog has an equivalent its name and hint are reused, so the two never read as different
# methods on the style screen.
_CATALOG_ONLY: dict[str, tuple[str, str]] = {
    "equation": ("방정식 세우기·풀기", "조건을 등식으로 쓰고 등식의 성질로 푼다"),
    "factorization": ("인수분해", "식을 인수의 곱으로 바꾸어 근이나 부호를 읽는다"),
    "complete_square": ("완전제곱식 만들기", "완전제곱식으로 고쳐 제곱근이나 꼭짓점을 구한다"),
    "sign_chart": ("부호표", "경계를 기준으로 구간마다 식의 부호를 조사한다"),
    "distance_formula": ("coordinate_distance", ""),
    "midpoint_formula": ("section_point", ""),
    "slope_formula": ("기울기 공식", "두 점의 y 변화량을 x 변화량으로 나누어 기울기를 구한다"),
    "pythagorean": ("pythagorean_theorem", ""),
    "similarity": ("similarity_ratio", ""),
    "prism_volume": ("기둥의 부피", "밑넓이와 높이의 곱"),
    "cylinder_volume": ("원기둥의 부피", "밑면의 넓이 πr²에 높이를 곱한다"),
    "cylinder_surface": ("원기둥의 겉넓이", "밑면 두 개와 옆면(2πr·h)의 넓이의 합"),
    "cone_volume": ("원뿔의 부피", "같은 밑면·높이인 원기둥 부피의 1/3"),
    "cone_surface": ("원뿔의 겉넓이", "밑면 πr²과 옆면 πrl(모선 l)의 합"),
    "sphere_volume": ("구의 부피", "(4/3)πr³"),
    "sphere_surface": ("구의 겉넓이", "4πr²"),
    "substitution": ("대입", "구한 값이나 식을 다른 식에 넣는다"),
    "check": ("검산", "구한 답을 원래 식이나 조건에 넣어 확인한다"),
}


@cache
def _entries() -> tuple[dict, ...]:
    curriculum = json.loads(METHODS_2022_PATH.read_text(encoding="utf-8"))["methods"]
    entries = [{"id": m["id"], "name": m["name"], "hint": m["hint"]} for m in curriculum]
    by_id = {entry["id"]: entry for entry in entries}
    for move, (name, hint) in _CATALOG_ONLY.items():
        alias = by_id.get(name)  # a tuple naming a methods_2022 id reuses that entry's words
        entries.append({"id": move, "name": alias["name"] if alias else name, "hint": alias["hint"] if alias else hint})
    return tuple(entries)


def method_catalog() -> list[dict]:
    """[{id, name, hint}], curriculum methods first, then the catalog-only moves; a fresh copy each call."""
    return [dict(entry) for entry in _entries()]


@cache
def method_aliases() -> dict[str, str]:
    """{catalog-only move: the methods_2022 id it is the same method as}, e.g. pythagorean -> pythagorean_theorem.
    Both ids can reach a generated path, but a teacher sees and sets one method (the style screen lists it once)."""
    return {move: name for move, (name, _hint) in _CATALOG_ONLY.items() if name in _by_id() and name not in _CATALOG_ONLY}


def method_name(move_id: str) -> str | None:
    return _by_id().get(move_id, {}).get("name")


@cache
def _by_id() -> dict[str, dict]:
    return {entry["id"]: entry for entry in _entries()}


@cache
def open_move_vocabulary() -> dict[str, str]:
    """What normalize_moves resolves an open-path move with: id -> id, and Korean name -> id for a model that
    answers with the name instead."""
    vocabulary = {entry["id"]: entry["id"] for entry in _entries()}
    for entry in _entries():
        vocabulary.setdefault(entry["name"], entry["id"])
    return vocabulary


@cache
def explore_method_catalog() -> dict[str, str]:
    """The compact {id: name} list the open explore call chooses each step's move from (curriculum methods only)."""
    return {entry["id"]: entry["name"] for entry in _entries() if entry["id"] not in _CATALOG_ONLY}
