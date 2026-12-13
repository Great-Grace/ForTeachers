"""Repairs made without another model call: the rejections a model cannot act on (captions, a radius written as point
names, too many frames, a stage that adds nothing) and the exact placement of points on a stated conic."""

from __future__ import annotations

import math
import re

from contracts import rejected as _rejected
from scene_geometry import _conic_shaped, _coords, _formatted, _number, _stage
from scene_schema import DRAWABLES, TOLERANCE
from scene_stages import _caption_invalid, _construction_at, _merge_stage


GENERIC_CAPTIONS = ("그래프", "그림", "도형", "그래프 그리기")


def _fix_captions(fixed: dict, notes: list[str]) -> dict:
    """Empty the scene caption and the stage captions that break the caption rule."""
    if "caption" in fixed and _caption_invalid(fixed.get("caption")):
        notes.append(f"dropped an invalid caption {fixed.get('caption')!r} (numbers, formulas or over 40 characters)")
        fixed = {**fixed, "caption": ""}
    caption = str(fixed.get("caption") or "").strip()
    if caption and (caption in GENERIC_CAPTIONS or ("그래프" in caption and not fixed.get("axes"))):
        # a figure without axes is not a 그래프, and 그래프 alone names nothing (2022 CSAT review, render sheet)
        notes.append(f"dropped the caption {caption!r} (a 그래프 caption needs axes and a kind)")
        fixed = {**fixed, "caption": ""}
    stages = list(fixed.get("stages") or [])
    if any(isinstance(entry, dict) and _caption_invalid(entry.get("caption", "")) for entry in stages):
        fixed = {**fixed, "stages": [{**entry, "caption": ""} if isinstance(entry, dict) and _caption_invalid(
            entry.get("caption", "")) else entry for entry in stages]}
        notes.append("dropped the stage captions that break the caption rule (numbers, formulas or over 40 characters)")
    return fixed


def _radius_from_names(circle, radius, coords: dict[str, tuple[float, float]]) -> float | None:
    """A radius written as a point name is the distance from the centre to that point; written as two point names,
    the distance between them."""
    if not isinstance(radius, str):
        return None
    if radius in coords and circle.get("center") in coords:
        return math.dist(coords[radius], coords[circle.get("center")])
    if len(radius) == 2 and set(radius) <= coords.keys():
        return math.dist(coords[radius[0]], coords[radius[1]])
    return None


def _fix_named_radii(fixed: dict, notes: list[str]) -> dict:
    """Give a circle whose radius is written as point names the number those points make."""
    coords = _coords(fixed)
    circles = []
    changed_radius = False
    for circle in fixed.get("circles", []):
        radius = circle.get("radius", "") if isinstance(circle, dict) else ""
        try:
            _number(radius)
            circles.append(circle)
            continue
        except ValueError:
            pass
        guess = _radius_from_names(circle, radius, coords)
        if guess and guess > TOLERANCE:
            circles.append({**circle, "radius": _formatted(guess)})
            notes.append(f"circle at {circle.get('center')}: radius {radius!r} read as the distance {radius} "
                         f"({_formatted(guess)})")
            changed_radius = True
        else:
            circles.append(circle)
    return {**fixed, "circles": circles} if changed_radius else fixed


def _at_first_stage(item):
    """An auxiliary element of stage 0 moved to stage 1; anything else as it is."""
    return {**item, "stage": 1} if isinstance(item, dict) and _stage(item) == 0 and item.get("aux") else item


def _holds_less(error: Exception) -> list[str]:
    """What the stored scene refused, one line per validation error."""
    return [str(item.get("msg", "")) + " at " + ".".join(str(part) for part in item.get("loc", ()))
            for item in error.errors()] if hasattr(error, "errors") else [str(error)]


def _move_given_aux(fixed: dict, notes: list[str]) -> dict:
    """Stage 0 is the problem's own figure: an auxiliary element placed there belongs to the first stage."""
    stages = list(fixed.get("stages") or [])
    if len(stages) <= 1:
        return fixed
    moved_aux = False
    for kind in DRAWABLES:
        original = fixed.get(kind) or []
        moved = [_at_first_stage(item) for item in original]
        if moved != original:
            fixed = {**fixed, kind: moved}
            moved_aux = True
    if moved_aux:
        notes.append("moved an auxiliary element from stage 0 to the first stage that draws it")
    return fixed


def _fold_decorative_stages(fixed: dict, notes: list[str]) -> dict:
    """A stage that draws nothing, or only shades or repeats a label, carries no construction: fold it into the
    previous stage."""
    while len(fixed.get("stages") or []) > 1:
        stages = fixed["stages"]
        folding = next((k for k in range(1, len(stages)) if not _construction_at(fixed, k)), None)
        if folding is None:
            break
        empty = not any(_stage(item) == folding for kind in DRAWABLES for item in fixed.get(kind) or [])
        fixed = _merge_stage(fixed, folding)
        notes.append(f"merged stage {folding} into stage {folding - 1} "
                     f"({'it added nothing' if empty else 'it added only shading or labels'})")
    return fixed


def _fold_recoloured_frames(fixed: dict, notes: list[str]) -> dict:
    """A frame that differs from the previous one only in highlight colour adds no information."""
    from server.scene_drawing import layout_scene, scene_from_stage
    while len(fixed.get("stages") or []) > 1:
        stages = fixed["stages"]
        try:
            spec = scene_from_stage(fixed)
        except (ValueError, TypeError, KeyError, IndexError) as error:
            # More than the stored scene holds (e.g. four curves): a rejected drawing, not a failed explanation
            raise _rejected("Scene does not match its own coordinates",
                            [f"the drawing holds less than this scene: {line}"
                             for line in _holds_less(error)[:4]]) from error
        def shape(frame, spec=spec):
            content = layout_scene(spec.model_copy(update={"frame": frame})).content
            content = re.sub(r'rgb\("[^"]*"\)', "rgb()", content)
            return re.sub(r"\d+(?:\.\d+)?pt", "pt", content)
        try:
            same = next((k for k in range(1, len(stages)) if shape(k) == shape(k - 1)), None)
        except (ValueError, TypeError, KeyError, IndexError):
            same = None
        if same is None:
            break
        fixed = _merge_stage(fixed, same)
        notes.append(f"merged stage {same} into stage {same - 1} (its frame differed only in highlight colour)")
    return fixed


def _fold_to_cap(fixed: dict, max_frames: int, notes: list[str]) -> dict:
    """More frames than the explanation's form shows: fold the stage that adds least, the later one on a tie. Stage 1
    folds into the problem's own figure only when no other stage is left, since its auxiliary lines would then sit
    in stage 0 and be sent back (live run I, 2026-12-06)."""
    while len(fixed.get("stages") or []) > max_frames:
        stages = fixed["stages"]
        scores = {k: sum(1 for kind in DRAWABLES for item in fixed.get(kind) or [] if _stage(item) == k)
                  for k in range(2 if len(stages) > 2 else 1, len(stages))}
        folding = min(scores, key=lambda k: (scores[k], -k))
        fixed = _merge_stage(fixed, folding)
        notes.append(f"merged stage {folding} into stage {folding - 1} (at most {max_frames} frames)")
    return fixed


def _auto_fix(output: dict, max_frames: int) -> tuple[dict, list[str]]:
    """The rejections a model cannot act on: captions, a radius written as a point name, too many frames, a shading-only
    stage. Fix them here and record a note, so no generation attempt is spent on them."""
    notes: list[str] = []
    fixed = _given_stage_entry(output, notes)
    fixed = _fix_captions(fixed, notes)
    fixed = _fix_equation_lengths(fixed, notes)
    fixed = _captioned_segments(fixed, notes)
    fixed = _fix_named_radii(fixed, notes)
    fixed = _move_given_aux(fixed, notes)
    fixed = _fold_decorative_stages(fixed, notes)
    fixed = _fold_recoloured_frames(fixed, notes)
    fixed = _fold_to_cap(fixed, max_frames, notes)
    return fixed, notes


def _given_stage_entry(output: dict, notes: list[str]) -> dict:
    """Stages listed from step 1 while the elements count stage 0 as the problem's figure: the list lacks the entry
    of stage 0. Live run I (2026-12-06) listed s1..s3 for elements staged 0..3 and spent a figure call on it; live run
    K listed s1, s2 for elements staged 0..1. A listed step that draws nothing new is folded later
    (_fold_decorative_stages)."""
    stages = output.get("stages") or []
    # Only a list of steps alone lacks the entry: one that already holds a "" entry has it misplaced instead
    if not stages or not all(isinstance(stage, dict) and stage.get("stepId") for stage in stages):
        return output
    used = {_stage(item) for kind in DRAWABLES for item in output.get(kind) or []}
    if 0 not in used or max(used) > len(stages):
        return output
    notes.append("added the entry of stage 0, the figure as the problem gives it")
    return {**output, "stages": [{"caption": "문제의 그림", "stepId": ""}, *stages]}


CAPTIONED_SEGMENT = re.compile(r"선분\s*([A-Z]'?)([A-Z]'?)")


def _captioned_segments(output: dict, notes: list[str]) -> dict:
    """A segment the caption names between two drawn points is drawn: live run I (2026-12-06) captioned a figure
    "삼각형의 무게중심과 선분 AG" and drew only the point G. It appears with the later of its two ends."""
    points = {p.get("name"): _stage(p) for p in output.get("points") or [] if isinstance(p, dict)}
    drawn = {frozenset((s.get("from"), s.get("to"))) for s in output.get("segments") or [] if isinstance(s, dict)}
    captions = [output.get("caption") or "", *[(st or {}).get("caption") or "" for st in output.get("stages") or []
                                               if isinstance(st, dict)]]
    added = []
    for a, b in (pair for caption in captions if isinstance(caption, str) for pair in CAPTIONED_SEGMENT.findall(caption)):
        if a in points and b in points and a != b and frozenset((a, b)) not in drawn:
            drawn.add(frozenset((a, b)))
            added.append({"from": a, "to": b, "aux": False, "length": "", "stage": max(points[a], points[b])})
    if not added:
        return output
    notes.append("drew the segment the caption names: " + ", ".join(s["from"] + s["to"] for s in added))
    return {**output, "segments": [*(output.get("segments") or []), *added]}


# A printed length or angle written as an equation (x=10, b=12): the value is its right side (live run H, 2026-12-06)
EQUATION_VALUE = re.compile(r"^\s*[A-Za-z][A-Za-z0-9']*\s*=\s*(\S.*)$")


def _fix_equation_lengths(output: dict, notes: list[str]) -> dict:
    def value(text):
        found = EQUATION_VALUE.match(text) if isinstance(text, str) else None
        return found.group(1).strip() if found else text

    segments = [{**s, "length": value(s.get("length"))} if isinstance(s, dict) else s
                for s in output.get("segments") or []]
    marks = [{**m, "value": value(m.get("value"))} if isinstance(m, dict) else m for m in output.get("marks") or []]
    if segments == (output.get("segments") or []) and marks == (output.get("marks") or []):
        return output
    notes.append("kept only the value of a printed length written as an equation")
    return {**output, "segments": segments, "marks": marks}


GUIDE_WORDS = ("점근선", "준선")


def _apply_conics(output: dict, stated: list | None, text: str) -> tuple[dict, set[int], list[str], list[str]]:
    """Curves written as a parabola, ellipse or hyperbola equation (x^2/9-y^2/16=1): which indexes they are, the
    points corrected to their exact positions (a point near a focus, vertex or the centre becomes that point; a point
    said to lie on the conic gets the exact coordinate for its x), and what does not hold. A conic must be one the
    problem's facts or the solution's math state when any are known; asymptotes or a directrix are drawn when the
    problem or the steps speak of them."""
    from conics import ConicError, number, read_conic
    from conics import text as exact_text
    curves = output.get("curves") if isinstance(output.get("curves"), list) else []
    found: dict[int, object] = {}
    issues: list[str] = []
    fixes: list[str] = []
    new_curves = list(curves)
    for i, c in enumerate(curves):
        expr = c.get("expr", "") if isinstance(c, dict) else ""
        if not _conic_shaped(expr):
            continue
        try:
            conic = read_conic(expr)
        except (TypeError, ValueError, ArithmeticError):
            conic = None
        if conic is None:
            issues.append(f"curve {i}: {expr} is neither a function of x nor the equation of a parabola, ellipse "
                          f"or hyperbola with axes along the coordinate axes")
            continue
        if stated and not any(conic.same_as(known) for known in stated):
            issues.append(f"curve {i}: {expr} is not a parabola, ellipse or hyperbola the problem or the solution "
                          f"states")
            continue
        found[i] = conic
        new_curves[i] = {**c, "guides": any(word in text for word in GUIDE_WORDS)}
    if not found:
        return output, set(), issues, fixes
    points = [dict(p) for p in output.get("points", []) if isinstance(p, dict)]
    on = {}
    for item in output.get("on_curves", []):
        if isinstance(item, dict) and item.get("curve") in found:
            on[item.get("point")] = found[item["curve"]]
    for point in points:
        try:
            x, y = float(number(point.get("x", ""))), float(number(point.get("y", "")))
        except (ConicError, TypeError, ValueError):
            continue
        name = point.get("name", "")
        if name in on:
            conic = on[name]
            try:
                exact = conic.on("x", number(point["x"]), near=y)
            except ConicError:
                try:
                    exact = conic.on("y", number(point["y"]), near=x)
                except ConicError:
                    issues.append(f"point {name}: the conic has no point at x = {point['x']}")
                    continue
            if exact_text(exact[1]) != point.get("y") or exact_text(exact[0]) != point.get("x"):
                fixes.append(f"placed {name} exactly on the conic")
            point["x"], point["y"] = exact_text(exact[0]), exact_text(exact[1])
            continue
        for conic in found.values():
            scale = max(float(conic.a), float(conic.b), abs(float(conic.p)), 1.0)
            for label, (sx, sy) in conic.special_points():
                if math.hypot(x - float(sx), y - float(sy)) <= 0.05 * scale:
                    if (exact_text(sx), exact_text(sy)) != (point.get("x"), point.get("y")):
                        fixes.append(f"placed {name} exactly at the {label}")
                    point["x"], point["y"] = exact_text(sx), exact_text(sy)
                    break
            else:
                continue
            break
    return {**output, "curves": new_curves, "points": points}, set(found), issues, fixes
