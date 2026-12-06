"""Semantic comparison of extracted facts against quoted source evidence.

The evidence is the source's own characters (LaTeX, `$`, `\\frac{q}{p}`); the value is written in the fact grammar
(`q/p`). A value that says the same thing as the evidence up to notation (evidence_match.canonical) is a match whatever
its key. The catalog contract keys a relation sign on its own (`relation: "="`); an open problem's facts are keyed
freely, so `relation` there may carry the whole statement (`a^3=q/p`). The 2027-09 paid run lost 공통 22 to the sign
rule being applied to such a statement (2026-11-17).
"""
from __future__ import annotations

import re
from typing import Any

from catalog_parser import InvalidMath, UnsupportedMath, _equal, parse_expression
from evidence_match import canonical, same_content

# Relation signs as the canonical text writes them (evidence_match folds `<=`, `\\le`, `≦` to ≤).
_SIGNS = ("≤", "≥", "≠", "<", ">", "=")
# `a != b` is not-equal; `3!=6` is a factorial followed by an equals sign (open_math grammar: not-equal takes spaces).
_NOT_EQUAL = re.compile(r"(?<![0-9A-Za-z)\]!])!=")


def _folded(text: str) -> str:
    """The canonical text with every spelling of a relation sign as one character."""
    return canonical(_NOT_EQUAL.sub("≠", text))[0]


def relation_sign(text: str) -> str | None:
    """The relation sign a statement is written with, or None for an expression."""
    folded = _folded(text)
    return next((sign for sign in _SIGNS if sign in folded), None)


def _bare_sign(value: str) -> str | None:
    """The sign when the value is nothing but a relation sign (the catalog convention)."""
    folded = _folded(value)
    return folded if folded in _SIGNS else None


def check_source_semantics(evidence: str, key: str, value: Any) -> tuple[str, str | None, str]:
    """Check whether extracted fact semantically matches quoted source text evidence."""
    if not isinstance(evidence, str) or not evidence.strip():
        return ("unsupported", None, "empty_evidence")

    if isinstance(value, str) and same_content(value, evidence):
        return ("match", None, "notation_equivalence")

    clean_ev = re.sub(r"\s+", "", evidence)
    clean_ev = re.sub(r"(\d)([a-z])", r"\1*\2", clean_ev)

    if key == "expression" and isinstance(value, str):
        clean_val = re.sub(r"\s+", "", value)
        clean_val = re.sub(r"(\d)([a-z])", r"\1*\2", clean_val)
        vars_all = tuple(sorted(set(re.findall(r"\b([a-z])\b", clean_ev + clean_val))))

        # 1. Equation in evidence
        if "=" in clean_ev:
            parts = clean_ev.split("=")
            if len(parts) == 2 and parts[0] and parts[1]:
                try:
                    diff = parse_expression(parts[0], vars_all) - parse_expression(parts[1], vars_all)
                    val_expr = parse_expression(clean_val, vars_all)
                    if _equal(val_expr, diff) or _equal(val_expr, -diff):
                        return ("match", None, "equation_equivalence")
                    return ("mismatch", "source_semantic_mismatch", f"Extracted expression '{value}' does not match equation '{evidence}'")
                except (InvalidMath, UnsupportedMath):
                    return ("unsupported", None, "unsupported_equation_math")

        # 2. Inequality in evidence
        ineq_op = next((op for op in ("<=", ">=", "<", ">") if op in clean_ev), None)
        if ineq_op:
            parts = clean_ev.split(ineq_op)
            if len(parts) == 2 and parts[0] and parts[1]:
                try:
                    diff = parse_expression(parts[0], vars_all) - parse_expression(parts[1], vars_all)
                    val_expr = parse_expression(clean_val, vars_all)
                    if _equal(val_expr, diff) or _equal(val_expr, -diff):
                        return ("match", None, "inequality_equivalence")
                    return ("mismatch", "source_semantic_mismatch", f"Extracted expression '{value}' does not match inequality '{evidence}'")
                except (InvalidMath, UnsupportedMath):
                    return ("unsupported", None, "unsupported_inequality_math")

        # 3. Plain expression
        try:
            ev_expr = parse_expression(clean_ev, vars_all)
            val_expr = parse_expression(clean_val, vars_all)
            if _equal(val_expr, ev_expr):
                return ("match", None, "expression_equivalence")
            return ("mismatch", "source_semantic_mismatch", f"Extracted expression '{value}' does not match evidence '{evidence}'")
        except (InvalidMath, UnsupportedMath):
            return ("unsupported", None, "non_algebraic_evidence")

    if key == "relation" and isinstance(value, str):
        sign = relation_sign(evidence)
        if sign is None:
            return ("unsupported", None, "unassessed_or_unsupported")
        bare = _bare_sign(value)
        if bare is not None:
            if bare == sign:
                return ("match", None, "relation_match")
            kind = "equation" if sign == "=" else f"inequality '{sign}'"
            return ("mismatch", "source_semantic_mismatch", f"Extracted relation '{value}' does not match {kind} in evidence")
        # The whole statement in the fact grammar: only the sign it is written with can be held against the evidence;
        # sides that differ by more than notation (a particle glued to the formula, `2*x` for `2x`) are not assessed.
        stated = relation_sign(value)
        if stated is not None and stated != sign:
            return ("mismatch", "source_semantic_mismatch",
                    f"Extracted relation '{value}' is written with '{stated}' but the evidence with '{sign}'")
        return ("unsupported", None, "relation_statement_unassessed")

    return ("unsupported", None, "unassessed_or_unsupported")
