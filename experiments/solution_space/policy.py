"""Deterministic teacher policy compilation, retrieval, and constrained selection."""

from __future__ import annotations

from copy import deepcopy

from contracts import ContractError, ExtractedFacts, GeneratedPath, GenerationRequest
from style_features import valid_rules


def compile_policy(request: GenerationRequest, facts: ExtractedFacts, policy: dict, examples: list[dict]) -> dict:
    if policy.get("teacher_id") != request.teacher_id:
        raise ContractError("Teacher policy ownership mismatch")
    direction = request.direction
    audience = direction.get("audience", "intermediate")
    context = {"audience": audience, "problem_type": facts.problem_type, "domain_id": request.domain_id}
    result = {
        "teacher_id": request.teacher_id, "version": policy.get("version", 1),
        "raw_instructions": policy.get("raw_instructions", ""),
        "granularity": direction.get("granularity", policy.get("granularity", "normal")),
        "emphasis": list(direction.get("emphasis", policy.get("emphasis", []))), "audience": audience,
        "must_use": sorted(set(policy.get("must_use", [])) | set(direction.get("must_use", []))),
        "must_not_use": sorted(set(policy.get("must_not_use", [])) | set(direction.get("must_not_use", []))),
        "move_preferences": deepcopy(policy.get("move_preferences", {})),
        # the rules of prose the teacher approved (ADR-016 A); the narrate stage is told and checked by them
        "style_rules": valid_rules(policy.get("style_rules")),
        "free_text": direction.get("free_text", ""), "examples": [], "active_rule_ids": [],
    }
    if any(not isinstance(v, list) or any(not isinstance(s, str) for s in v)
           for v in (policy.get("must_use", []), policy.get("must_not_use", []), direction.get("must_use", []), direction.get("must_not_use", []))):
        raise ContractError("Invalid method constraints")
    for rule in policy.get("rules", []):
        when, effect = rule.get("when"), rule.get("effect")
        if not isinstance(when, dict) or not isinstance(effect, dict):
            raise ContractError("Conditional teacher rules must be typed objects")
        if when.get("field") not in context or when.get("op") not in ("eq", "in"):
            raise ContractError("Unsupported teacher predicate")
        value = when.get("value")
        if when["op"] == "in" and not isinstance(value, list):
            raise ContractError("Predicate in requires a list")
        matched = context[when["field"]] == value if when["op"] == "eq" else context[when["field"]] in value
        if matched:
            if effect.keys() - {"granularity", "emphasis", "prefer_move", "must_use", "must_not_use"}:
                raise ContractError("Unsupported conditional effect")
            if "granularity" in effect and "granularity" not in direction:
                result["granularity"] = effect["granularity"]
            if "emphasis" in effect and "emphasis" not in direction:
                result["emphasis"] = list(effect["emphasis"])
            if effect.get("prefer_move"):
                move = effect["prefer_move"]
                result["move_preferences"][move] = result["move_preferences"].get(move, 0) + 2
            if "must_use" in effect:
                rule_must = effect["must_use"] if isinstance(effect["must_use"], list) else [effect["must_use"]]
                result["must_use"] = sorted(set(result["must_use"]) | set(rule_must))
            if "must_not_use" in effect:
                rule_not = effect["must_not_use"] if isinstance(effect["must_not_use"], list) else [effect["must_not_use"]]
                result["must_not_use"] = sorted(set(result["must_not_use"]) | set(rule_not))
            result["active_rule_ids"].append(rule.get("id", "rule"))
    if result["granularity"] not in ("fine", "normal", "coarse"):
        raise ContractError("Unsupported explanation granularity")
    if any(not isinstance(s, str) for s in result["emphasis"]) or not isinstance(result["raw_instructions"], str):
        raise ContractError("Invalid teacher explanation instructions")
    if set(result["must_use"]) & set(result["must_not_use"]):
        raise ContractError("Required and forbidden methods conflict")
    if request.variant == "rag":
        eligible = [e for e in examples if e.get("teacher_id") == request.teacher_id
                    and e.get("approved") is True and e.get("rights") == "project_authored"
                    and e.get("problem_family") != request.problem_family
                    and e.get("case_id") != request.catalog_id
                    and e.get("problem_type", e.get("unit")) == facts.problem_type]
        result["examples"] = sorted(eligible, key=lambda e: str(e.get("id", "")))[:2]
    return result


def prompt_policy(compiled: dict, variant: str) -> dict:
    if variant == "raw":
        return {k: compiled[k] for k in ("teacher_id", "version", "raw_instructions", "free_text", "audience")}
    return deepcopy(compiled)


def select_path(paths: list[GeneratedPath], compiled: dict, allowed: frozenset[str],
                standardness=None) -> tuple[GeneratedPath | None, list[dict]]:
    """Verified first, then the teacher's preferences, then how standard the path is for the class
    (standardness(path) -> comparable, higher is more standard; ADR-008), then the path id."""
    must = set(compiled["must_use"])
    forbidden = set(compiled["must_not_use"])
    scores = []
    candidates = []
    for path in paths:
        moves = set(path.moves)
        if not moves <= allowed or moves & forbidden or not must <= moves:
            continue
        score = sum(compiled["move_preferences"].get(m, 0) for m in moves)
        scores.append({"path_id": path.id, "score": score})
        rank = tuple(-v for v in standardness(path)) if standardness else ()
        candidates.append((1 if path.verified else 0, score, rank, path.id, path))
    candidates.sort(key=lambda x: (-x[0], -x[1], x[2], x[3]))
    scores.sort(key=lambda x: (-x["score"], x["path_id"]))
    return (candidates[0][4] if candidates else None), scores
