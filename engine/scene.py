"""Explanation drawings (F8): a coordinate scene the illustrate stage writes, checked against its own coordinates.

The model places named points and lists what to draw (segments, polygons, circles, curves, shaded regions, right-angle
and angle marks). Every number printed on the drawing is checked from the coordinates before it is drawn: a labelled
length is the distance between its end points, a marked angle is the angle the points make, a point said to be on a
curve satisfies the curve, a curve is a function the solution or the problem states, and the teacher-confirmed figure
lengths hold. A scene that fails any check is sent back with the reasons, and is not drawn if it still fails.
"""

from __future__ import annotations

import math
import re

from contracts import ContractError
from contracts import rejected as _rejected
from scene_checks import (
    _element_issues,
    _fact_issues,
    _radius_issues,
    _stated_length_issues,
    _value_display_issues,
)
from scene_construct import with_constructions
from scene_geometry import _close, _coords, _stage
from scene_geometry import _function as _function  # noqa: PLC0414 - explicit re-export
from scene_geometry import _number as _number  # noqa: PLC0414 - explicit re-export
from scene_geometry import known_functions as known_functions  # noqa: PLC0414 - explicit re-export
from scene_pruning import _compact_stages, _drop_untied, _rename_primes
from scene_pruning import decoration_note as decoration_note  # noqa: PLC0414 - explicit re-export
from scene_repair import _apply_conics, _auto_fix
from scene_schema import AUX_SCHEMA as AUX_SCHEMA  # noqa: PLC0414 - explicit re-export
from scene_schema import (
    DRAWABLES,
    MAX_AUX,
    MAX_STAGES,
    plain_names,
    stage_cap,
    with_plain_names,
)
from scene_schema import ILLUSTRATE_TASK as ILLUSTRATE_TASK  # noqa: PLC0414 - explicit re-export
from scene_schema import SCENE_SCHEMA as SCENE_SCHEMA  # noqa: PLC0414 - explicit re-export
from scene_schema import STAGE_CAPS as STAGE_CAPS  # noqa: PLC0414 - explicit re-export
from scene_schema import STAGE_SCHEMA as STAGE_SCHEMA  # noqa: PLC0414 - explicit re-export
from scene_schema import wants_drawing as wants_drawing  # noqa: PLC0414 - explicit re-export
from scene_stages import _merge_stage, _stage_issues
from scene_steps import (
    _math_exprs,
    _stage_text,
)
from scene_ties import _spoken_by_steps
from scene_told import unnamed_untold, untold_lengths


def _without_bare_origin(output: dict, told: list[str]) -> tuple[dict, list[str]]:
    """A graph's point O at the origin that nothing joins and no step names is left out: the renderer names the origin
    itself, and the untied O cost two repairs in live run G (2026-12-05)."""
    if not output.get("axes"):
        return output, []
    used = {name for s in output.get("segments") or [] if isinstance(s, dict) for name in (s.get("from"), s.get("to"))}
    used |= {name for poly in output.get("polygons") or [] if isinstance(poly, dict) for name in poly.get("vertices") or []}
    used |= {c.get("center") for c in output.get("circles") or [] if isinstance(c, dict)}
    used |= {name for m in output.get("marks") or [] if isinstance(m, dict) for name in (m.get("vertex"), m.get("from"), m.get("to"))}
    used |= {name for a in output.get("aux") or [] if isinstance(a, dict) for name in a.get("args") or []}
    named = any(re.search(r"(?<![A-Za-z])O(?![A-Za-z'0-9])", str(text or "")) for text in told)

    def bare(point) -> bool:
        return (isinstance(point, dict) and point.get("name") == "O" and not point.get("aux")
                and str(point.get("x")).strip() == "0" and str(point.get("y")).strip() == "0")

    if named or "O" in used or not any(bare(point) for point in output.get("points") or []):
        return output, []
    return ({**output, "points": [point for point in output["points"] if not bare(point)]},
            ["left out the origin O the renderer already names"])


def _without_directrix_ends(output: dict, told: list[str]) -> tuple[dict, list[str]]:
    """Auxiliary points a scene put on a parabola's directrix only to draw it (D1, D2 and the segment between them),
    when the problem or the steps speak of the directrix: the renderer draws the directrix itself, and the untied
    D1, D2 cost a repair in live runs G and H (2026-12-05..06). Run after the constructions, so a foot built from
    them already has its coordinates."""
    from conics import read_conic
    if not any("준선" in str(text or "") or "directrix" in str(text or "") for text in told):
        return output, []
    lines = []
    for curve in output.get("curves") or []:
        conic = read_conic(curve.get("expr", "")) if isinstance(curve, dict) else None
        if conic is not None and conic.kind == "parabola":
            lines.append((0 if conic.axis == "x" else 1, float(conic.h - conic.p if conic.axis == "x" else conic.k - conic.p)))
    if not lines:
        return output, []
    coords = _coords(output)
    on_line = {p.get("name") for p in output.get("points") or [] if isinstance(p, dict) and p.get("aux")
               and p.get("name") in coords and any(abs(coords[p["name"]][i] - at) < 1e-9 for i, at in lines)}
    if not on_line:
        return output, []
    # a point that anything but a segment between two such points uses stays
    for s in output.get("segments") or []:
        ends = {s.get("from"), s.get("to")} if isinstance(s, dict) else set()
        if not ends <= on_line:
            on_line -= ends
    for kind, keys in (("polygons", ("vertices",)), ("marks", ("vertex", "from", "to")), ("circles", ("center",)),
                       ("aux", ("args",))):
        for item in output.get(kind) or []:
            for key in keys:
                value = item.get(key) if isinstance(item, dict) else None
                on_line -= set(value) if isinstance(value, list) else {value}
    if not on_line:
        return output, []
    return ({**output,
             "points": [p for p in output["points"] if not (isinstance(p, dict) and p.get("name") in on_line)],
             "segments": [s for s in output.get("segments") or []
                          if not (isinstance(s, dict) and {s.get("from"), s.get("to")} <= on_line)]},
            ["left out the points drawn only to show the directrix, which is drawn for you"])


def _noted(scene: dict, *notes: str) -> dict:
    """The scene with what was done to keep it added to its auto_fixed notes."""
    return {**scene, "auto_fixed": [*(scene.get("auto_fixed") or []), *notes]}


def _passing(check, candidate: dict) -> dict | None:
    """The checked scene, or None when the candidate is rejected (or draws nothing)."""
    try:
        return check(candidate)
    except ContractError:
        return None


def _salvage_by_pruning(output: dict, check, steps: list[str] | None, given: str,
                        step_ids: list[str] | None) -> dict | None:
    """From the last stage back, drop what the stage's own step does not tie; the first candidate that passes."""
    stages = output.get("stages") or []
    candidate = output
    for k in range(len(stages) - 1, -1, -1):
        stage_steps = _stage_text(stages[k], steps or [], step_ids) if k else ([given] if given else [])
        candidate, dropped = _drop_untied(candidate, candidate.get("aux") or [], stage_steps, given,
                                          only_stage=k if stages else None)
        if not dropped:
            continue
        candidate = _compact_stages(candidate)
        scene = _passing(check, candidate)
        if scene is not None:
            return _noted(scene, *dropped, "kept the largest valid part of the drawing")
    return None


def _salvage_by_merging(output: dict, check) -> tuple[dict | None, dict]:
    """Fold the last stage into the one before it until the scene passes. Returns the passing scene (None when even
    one stage fails) and the scene as far as it was folded."""
    best = output
    while True:
        scene = _passing(check, best)
        if scene is not None:
            if best is not output:
                scene = _noted(scene, "kept the largest valid part of the drawing")
            return scene, best
        stages = best.get("stages") or []
        if len(stages) <= 1:
            return None, best
        best = _merge_stage(best, len(stages) - 1)


def _given_figure(best: dict) -> dict:
    """The scene as one drawing without stages: every element moves to stage 0."""
    given_only = {**best, "stages": []}
    return given_only | {kind: [{**item, "stage": 0} if isinstance(item, dict) else item
                                for item in given_only.get(kind) or []] for kind in DRAWABLES}


def _without_auxiliary(given_only: dict) -> dict:
    """The figure without its auxiliary elements, constructions and on-curve claims."""
    stripped = {**given_only, "aux": []}
    for kind in DRAWABLES:
        if kind == "aux":
            continue
        stripped[kind] = [item for item in given_only.get(kind) or []
                          if not (isinstance(item, dict) and item.get("aux"))]
    stripped["on_curves"] = []
    return stripped


def salvage_scene(output: dict, facts: list[str] | None = None, functions: list | None = None,
                  steps: list[str] | None = None, given: str = "", step_ids: list[str] | None = None,
                  step_math: list[str] | None = None, max_frames: int = MAX_STAGES,
                  frame: str = "", conics: list | None = None, stated: list[str] | None = None,
                  piecewise: list | None = None) -> dict | None:
    """The largest valid drawing left: drop failing stages from the end, renumber, and as a last resort keep only the
    given figure. None only when even stage 0 cannot be drawn."""
    output, steps, given = with_plain_names(output), _plain_texts(steps), plain_names(given)

    def check(candidate):
        return check_scene(candidate, facts, functions, steps, given, step_ids=step_ids, step_math=step_math,
                           max_frames=max_frames, frame=frame, conics=conics, stated=stated, piecewise=piecewise)

    scene = _salvage_by_pruning(output, check, steps, given, step_ids)
    if scene is not None:
        return scene
    scene, best = _salvage_by_merging(output, check)
    if scene is not None:
        return scene
    given_only = _given_figure(best)
    scene = _passing(check, given_only)
    if scene is not None:
        return _noted(scene, "kept only the given figure")
    scene = _passing(check, _without_auxiliary(given_only))
    return _noted(scene, "removed auxiliary elements to keep the figure") if scene is not None else None


def _prune_untied(output: dict, steps: list[str], given: str, step_ids: list[str] | None) -> tuple[dict, list[str]]:
    """Rename a primed point to the steps' name and drop the additions the steps do not tie, each stage against its
    own step. Returns the scene and a note for each change."""
    output, notes = _rename_primes(output, steps)
    stages = output.get("stages") if isinstance(output.get("stages"), list) else []
    for k in range(1, len(stages)):
        entries = output.get("aux") or []
        output, dropped = _drop_untied(output, entries if isinstance(entries, list) else [],
                                       _stage_text(stages[k], steps, step_ids), given, only_stage=k)
        notes.extend(dropped)
    output = _compact_stages(output)
    if not stages:
        entries = output.get("aux") or []
        output, dropped = _drop_untied(output, entries if isinstance(entries, list) else [], steps, given)
        notes.extend(dropped)
    return output, notes


def _printed_step_lengths(output: dict, stage_math: dict[int, str]) -> tuple[dict, list[str]]:
    """A stage whose step computes a length that exactly one of its new segments has, left without a label: the
    value is printed on it here instead of a figure call being spent to add it (live run K: CH = √3)."""
    points, notes = _coords(output), []
    segments = [dict(s) for s in output.get("segments") or []]
    for k, text in stage_math.items():
        for value, expr in _math_exprs(text):
            carrying = [s for s in segments if _stage(s) == k and {s.get("from"), s.get("to")} <= points.keys()
                        and _close(math.dist(points[s["from"]], points[s["to"]]), value)]
            if len(carrying) == 1 and not str(carrying[0].get("length") or "").strip():
                carrying[0]["length"] = expr
                notes.append(f"printed {expr} on segment {carrying[0]['from']}{carrying[0]['to']}, the length its step "
                             "computes")
    return ({**output, "segments": segments}, notes) if notes else (output, [])


def _stage_math(stages: list, step_ids: list[str] | None, step_math: list[str] | None) -> dict[int, str]:
    """The math of the step each stage after 0 shows, for the stages whose step is known."""
    found = {}
    for k in range(1, len(stages)):
        step_id = stages[k].get("stepId", "") if isinstance(stages[k], dict) else ""
        if step_ids and step_id in step_ids and step_math and step_ids.index(step_id) < len(step_math):
            found[k] = step_math[step_ids.index(step_id)] or ""
    return found


def _step_issues(output: dict, aux: list, steps: list[str], given: str, step_ids: list[str] | None,
                 step_math: list[str] | None) -> list[str]:
    """What the steps do not tie: a staged scene is judged stage by stage against each stage's own step, and must
    print the value that step computes."""
    stages = output.get("stages") if isinstance(output.get("stages"), list) else []
    if not stages:
        return _spoken_by_steps(output, aux, steps, given)
    issues: list[str] = []
    for k in range(1, len(stages)):
        issues.extend(_spoken_by_steps(output, aux, _stage_text(stages[k], steps, step_ids), given, only_stage=k))
    issues.extend(_value_display_issues(output, _stage_math(stages, step_ids, step_math)))
    return issues


def _placed_on_conics(output: dict, conics: list | None, given: str,
                      steps: list[str] | None) -> tuple[dict, set[int], list[str], list[str]]:
    """_apply_conics, or the scene untouched when the aid itself fails: an exact-placement aid never stops the
    explanation."""
    try:
        return _apply_conics(output, conics, " ".join([given, *(steps or [])]))
    except (TypeError, ValueError, ArithmeticError):
        return output, set(), [], []


def _plain_texts(texts: list | None) -> list | None:
    """The texts with their point names as a scene writes them (F_1 as F1); None stays None."""
    return None if texts is None else [plain_names(text) for text in texts]


def _text_steps(steps: list | None) -> list[str] | None:
    """The steps that are text; None stays None (a scene checked without its explanation)."""
    return None if steps is None else [text for text in steps if isinstance(text, str)]


def _with_notes(output: dict, notes: list[str], fixes: list[str]) -> dict:
    """The accepted scene with what was dropped and what was fixed recorded on it."""
    if notes:
        output = {**output, "dropped": [*(output.get("dropped") or []), *notes]}
    if fixes:
        output = {**output, "auto_fixed": [*(output.get("auto_fixed") or []), *fixes]}
    return output


def check_scene(output: dict, facts: list[str] | None = None, functions: list | None = None,
                steps: list[str] | None = None, given: str = "", drop_untied: bool = False,
                step_ids: list[str] | None = None, step_math: list[str] | None = None,
                max_frames: int = MAX_STAGES, frame: str = "", conics: list | None = None,
                stated: list[str] | None = None, piecewise: list | None = None) -> dict | None:
    """The scene when it holds, None when the model chose not to draw; raises with every reason it fails. `steps` is
    the explanation's step text and math and `given` the problem: a scene drawn beside them may add only what they
    name, use or construct. With staged scenes each addition is judged against its own step's text (`step_ids` names
    the steps in the same order as `steps`, and `step_math` their math, so a stage must print the value the step
    computes). `max_frames` caps the stages for short explanations and `frame` is the explanation's form, whose own
    cap (three for standard and mistakes, five for a lesson) applies. A scene over the cap is folded into fewer frames
    by _auto_fix, so one generation is not spent on frames the form does not show. With `drop_untied` the untied
    additions are removed with a recorded note instead of being sent back, so one decorative element never costs the
    whole figure. `stated` is what else the problem states (the facts' values), so a printed length or a point
    name it writes counts as told; `piecewise` the problem's piecewise functions (scene_piecewise), against which
    open and closed dots are checked. Once the scene holds, the points no text names lose their letters and the
    lengths no text writes their labels (scene_told)."""
    if not isinstance(output, dict):
        raise _rejected("Scene is invalid", ["output must be an object"])
    if not output.get("draw"):
        return None
    max_frames = stage_cap(frame, max_frames)
    # F_1, F_{1} and \\mathrm{F}_1 are the point F1, in the scene and in the texts it is read against
    output, steps, given = with_plain_names(output), _plain_texts(steps), plain_names(given)
    output, construction_issues = with_constructions(output)
    if construction_issues:
        # A point that cannot be built cannot be drawn: the drawing checks below would only report its empty y
        raise _rejected("Scene does not match its own coordinates", construction_issues)
    output, origin_fixes = _without_bare_origin(output, [*(steps or []), given])
    output, directrix_fixes = _without_directrix_ends(output, [*(steps or []), given])
    output, conic_indexes, conic_issues, conic_fixes = _placed_on_conics(output, conics, given, steps)
    output, fixes = _auto_fix(output, max_frames)
    if step_math is not None and isinstance(output.get("stages"), list):
        output, length_fixes = _printed_step_lengths(output, _stage_math(output["stages"], step_ids, step_math))
        fixes = [*fixes, *length_fixes]
    notes: list[str] = []
    steps = _text_steps(steps)
    told = [*steps, given, *(step_math or []), *(_plain_texts(stated) or [])] if steps is not None and given else None

    if steps is not None and drop_untied:
        output, notes = _prune_untied(output, steps, given, step_ids)
    issues: list[str] = list(conic_issues)
    points, curves, aux = _element_issues(output, functions, conic_indexes, issues, piecewise)
    issues.extend(_stage_issues(output, steps, step_ids, max_frames))
    issues.extend(_radius_issues(output))
    if steps is not None and not drop_untied:
        issues.extend(_step_issues(output, aux[:MAX_AUX], steps, given, step_ids, step_math))
    issues.extend(_fact_issues(facts, points))
    issues.extend(_stated_length_issues(given, points))
    if not points and not curves:
        issues.append("a drawing needs points or a curve")
    if issues:
        raise _rejected("Scene does not match its own coordinates", issues)
    if told is not None:
        output, unnamed = unnamed_untold(output, told)
        output, unused = untold_lengths(output, told)
        fixes = [*fixes, *unnamed, *unused]
    return _with_notes(output, notes, [*origin_fixes, *directrix_fixes, *conic_fixes, *fixes])
