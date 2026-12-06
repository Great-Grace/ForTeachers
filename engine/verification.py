"""Independent, fail-closed checks for the deliberately small math-v1 scope.

Facts, never CheckSpec parameters, define the problem. Expressions use a bounded
recursive-descent grammar; neither Python evaluation nor SymPy's parser is used.
"""
from __future__ import annotations

from catalog_checks import verify_path
from catalog_contract import DOMAIN_METHODS, METHODS, PROBLEM_METHODS, VERIFIER_CONTRACT
from catalog_parser import InvalidMath, UnsupportedMath, parse_expression
from source_semantics import check_source_semantics

__all__ = [
    "DOMAIN_METHODS",
    "METHODS",
    "PROBLEM_METHODS",
    "VERIFIER_CONTRACT",
    "InvalidMath",
    "UnsupportedMath",
    "check_source_semantics",
    "parse_expression",
    "verify_path",
]
