"""Method catalog and verifier contract constants for the math-v1 scope."""
from __future__ import annotations

METHODS = frozenset({
    "equation", "factorization", "quadratic_formula", "complete_square", "sign_chart",
    "vertex_formula", "distance_formula", "midpoint_formula", "slope_formula",
    "pythagorean", "similarity", "prism_volume", "cylinder_volume", "cylinder_surface",
    "cone_volume", "cone_surface", "sphere_volume", "sphere_surface", "substitution", "check",
})
_ALGEBRA = frozenset({"equation", "factorization", "quadratic_formula", "complete_square", "substitution", "check"})
_SOLID = frozenset({"prism_volume", "cylinder_volume", "cylinder_surface", "cone_volume", "cone_surface", "sphere_volume", "sphere_surface", "pythagorean", "check"})
DOMAIN_METHODS = {
    "kr-middle-algebra-v1": _ALGEBRA | {"vertex_formula"},
    "kr-high1-algebra-v1": _ALGEBRA | {"sign_chart", "vertex_formula"},
    "kr-middle-plane-v1": frozenset({"pythagorean", "similarity", "equation", "check"}),
    "kr-high1-coordinate-v1": frozenset({"distance_formula", "midpoint_formula", "slope_formula", "pythagorean", "equation", "check"}),
    "kr-middle-solid-v1": _SOLID,
    "kr-middle-high1-v1": METHODS,
}

PROBLEM_METHODS = {
    "linear_equation": {"equation", "substitution", "check"},
    "quadratic_equation": set(_ALGEBRA),
    "quadratic_inequality": set(_ALGEBRA | {"sign_chart"}),
    "vertex": {"vertex_formula", "complete_square", "check"},
    "distance": {"distance_formula", "pythagorean", "check"},
    "midpoint": {"midpoint_formula", "check"},
    "slope": {"slope_formula", "check"},
    "pythagorean": {"pythagorean", "equation", "check"},
    "similarity": {"similarity", "equation", "check"},
    **{p: {p, "check"} for p in _SOLID - {"check", "pythagorean"}},
}

# Included in provider context so schema-valid output can also use the verifier's
# precise source and mathematical language, without receiving an answer oracle.
VERIFIER_CONTRACT = {
    "version": "math-v1",
    "facts_by_problem_type": {
        "linear_equation": ["expression", "relation (=)", "variable (optional, default x)"],
        "quadratic_equation": ["expression", "relation (=)", "variable (optional, default x)"],
        "quadratic_inequality": ["expression", "relation (<, <=, >, >=)", "variable (optional, default x)"],
        "vertex": ["expression", "variable (optional, default x)"],
        "distance": ["points: two [x,y] pairs"],
        "midpoint": ["points: two [x,y] pairs"],
        "slope": ["points: two [x,y] pairs"],
        "pythagorean": ["a", "b", "right_angle: explicit true"],
        "similarity": ["known_length", "scale_factor", "similar: explicit true"],
        "prism_volume": ["base_area", "height"],
        "cylinder_volume": ["radius", "height"],
        "cylinder_surface": ["radius", "height"],
        "cone_volume": ["radius", "height"],
        "cone_surface": ["radius", "height", "slant_height"],
        "sphere_volume": ["radius"],
        "sphere_surface": ["radius"],
    },
    "expression_grammar": "Numbers, single lowercase variable, + - * / ^, parentheses, numeric sqrt(...), pi. Use ^, never **. No variable denominators, negative variable powers, or variable square roots.",
    "answers": "Equation roots: list. Vertex/midpoint: [x,y]. Other numeric results: number or exact expression string. Inequality: {intervals:[{lower,upper,lower_closed,upper_closed}]}; null infinities with open ends.",
    "checks": {
        "identity": "math left=right; identity must equal the source polynomial",
        "equation": "math left=right; real solution set must equal the original equation",
        "inequality": "math left<right (or <=, >, >=); solution set and boundaries must match the source",
        "value": "math scalar expression or numerical expression=result equal to the source result; when the result is roots, an inequality solution or coordinates, only a true closed arithmetic equality with no variable ((-3+5)/2=1, 3*5+4=19); give the whole answer with answer",
        "answer": "math JSON roots/coordinates/intervals, or exact scalar expression",
        "premise": "math right_angle or similar; explicit true source premise required",
        "discriminant": "math numerical b^2-4*a*c=result; source quadratic coefficients checked",
    },
    "step_rules": "Every step needs checks with parameters={}; each check cites the source_fact_ids it uses, and together the path's checks cite every required fact. Put all numerical assertions in math; claim is procedural prose without new numerical or mathematical assertions and without any digits (write 'add the constant to both sides', not 'add 5 to both sides'; a digit that is part of a name, F_1 or x_2, is fine), unless claim repeats math exactly. Unsupported proofs never pass.",
    "dimensions": "Lengths, height, radius, areas and scale factors must be positive. Cone slant_height^2=radius^2+height^2.",
}
