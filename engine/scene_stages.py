"""The stages of an evolving figure: what each stage must add, which stage an element may use, and folding one stage
into the one before it."""

from __future__ import annotations

import re

from scene_geometry import _segment_key, _stage
from scene_schema import DRAWABLES, MAX_STAGES


def _stage_entry_problems(k: int, stage) -> list[str]:
    if not isinstance(stage, dict):
        return [f"stage {k}: an object with stepId and caption"]
    issues = []
    caption = stage.get("caption", "")
    if not isinstance(caption, str) or len(caption) > 40 or re.search(r"[0-9$=]", caption):
        issues.append(f"stage {k} caption: a few Korean words, at most 40 characters, without numbers or formulas")
    step_id = stage.get("stepId", "")
    if not isinstance(step_id, str):
        issues.append(f"stage {k}: stepId is a step id, \"\" for stage 0")
    elif k == 0 and step_id:
        issues.append("stage 0 is the figure as the problem gives it: its stepId is \"\"")
    elif k and not step_id:
        issues.append(f"stage {k}: stepId names the step whose addition it shows")
    return issues


def _stage_caption_problems(stages: list) -> list[str]:
    issues = []
    for k, stage in enumerate(stages):
        issues.extend(_stage_entry_problems(k, stage))
    return issues


def _adds_segment(output: dict, stage: int, earlier: set[frozenset[str]]) -> bool:
    for s in output.get("segments", []):
        if _stage(s) == stage and _segment_key(s) not in earlier:
            return True
    return False


def _adds_polygon(output: dict, stage: int, earlier: set[frozenset[str]]) -> bool:
    """A polygon of this stage with a new vertex or an edge not drawn before; a shaded polygon whose edges already
    exist adds no information."""
    for poly in output.get("polygons", []):
        if _stage(poly) != stage:
            continue
        vertices = poly.get("vertices", [])
        edges = {frozenset((vertices[i], vertices[(i + 1) % len(vertices)])) for i in range(len(vertices))}
        if any(_stage(p) == stage for p in output.get("points", []) if p.get("name") in vertices) or not edges <= earlier:
            return True
    return False


def _adds_round_or_mark(output: dict, stage: int) -> bool:
    """A circle, curve or auxiliary construction of this stage, or a mark that prints a value or a right angle."""
    if any(_stage(c) == stage for kind in ("circles", "curves", "aux") for c in output.get(kind) or []):
        return True
    for mark in output.get("marks", []):
        if _stage(mark) == stage and (mark.get("value") or mark.get("kind") == "right_angle"):
            return True
    return False


def _construction_at(output: dict, stage: int) -> bool:
    """Whether a stage adds a construction (a new point, line, circle, curve or new shape, or a marked value) rather
    than only shading or a duplicated label. A shaded polygon whose edges already exist adds no information."""
    if any(_stage(p) == stage for p in output.get("points", [])):
        return True
    earlier = {_segment_key(s) for s in output.get("segments", []) if _stage(s) < stage}
    if _adds_segment(output, stage, earlier) or _adds_polygon(output, stage, earlier):
        return True
    return _adds_round_or_mark(output, stage)


def _merge_stage(output: dict, stage: int) -> dict:
    """Fold one stage into the one before it: its elements move there and later stages move up one."""
    stages = list(output.get("stages") or [])
    if not 1 <= stage < len(stages):
        return output
    merged = dict(output)
    for kind in DRAWABLES:
        items = []
        for item in output.get(kind) or []:
            if not isinstance(item, dict):
                items.append(item)
                continue
            current = _stage(item)
            items.append({**item, "stage": current - 1} if current >= stage else item)
        merged[kind] = items
    merged["stages"] = [entry for index, entry in enumerate(stages) if index != stage]
    return merged


def _caption_invalid(text) -> bool:
    return not isinstance(text, str) or len(text) > 40 or bool(re.search(r"[0-9$=]", text))


def _unstaged_issues(output: dict) -> list[str]:
    """A scene without stages is one drawing: no element may carry a stage number."""
    issues = []
    for kind in DRAWABLES:
        for item in output.get(kind) or []:
            if _stage(item) != 0:
                issues.append(f"{kind}: stage {_stage(item)} but the scene declares no stages")
                break
    return issues


def _step_order_issues(stages: list, step_ids: list[str]) -> list[str]:
    """Each stage after 0 shows a step of this solution, and later stages show later steps."""
    issues = []
    known = set(step_ids)
    positions = []
    for k, stage in enumerate(stages[1:], 1):
        step_id = stage.get("stepId") if isinstance(stage, dict) else None
        if isinstance(step_id, str) and step_id:
            if step_id not in known:
                issues.append(f"stage {k}: step {step_id!r} is not a step of this solution")
            else:
                positions.append(step_ids.index(step_id))
    if positions != sorted(set(positions)):
        issues.append("stages: each later stage must show a later step")
    return issues


def _stage_content_issues(output: dict, stages: list) -> list[str]:
    """Every element belongs to a declared stage, stage 0 holds the given figure, and each later stage adds a
    construction."""
    issues = []
    present = {k: 0 for k in range(len(stages))}
    for kind in DRAWABLES:
        for item in output.get(kind) or []:
            stage = _stage(item)
            if not 0 <= stage < len(stages):
                issues.append(f"{kind}: stage {stage} is outside 0..{len(stages) - 1}")
            else:
                present[stage] += 1
    if not present[0]:
        issues.append("stage 0: the drawing needs the figure as the problem gives it")
    for k in range(1, len(stages)):
        if not present[k]:
            issues.append(f"stage {k}: adds nothing; leave it out or draw the construction it adds")
        elif not _construction_at(output, k):
            issues.append(f"stage {k}: adds only shading or labels; merge it into the previous stage or draw the "
                          f"construction its step uses")
    return issues


def _given_aux_issues(output: dict) -> list[str]:
    """Stage 0 is the problem's own figure: no auxiliary element belongs there (one reason per kind)."""
    issues = []
    for kind in DRAWABLES:
        for item in output.get(kind) or []:
            if isinstance(item, dict) and _stage(item) == 0 and item.get("aux"):
                issues.append(f"{kind}: stage 0 is the figure as the problem gives it; an auxiliary element belongs "
                              f"to the stage of the step that draws it")
                break
    return issues


def _later_points(owner: str, stage: int, names: list, point_stages: dict[str, int]) -> list[str]:
    """The points an element of this stage uses that only appear at a later stage."""
    found = []
    for name in names:
        if isinstance(name, str) and name in point_stages and point_stages[name] > stage:
            found.append(f"{owner} (stage {stage}) uses point {name} that appears at stage {point_stages[name]}")
    return found


def _shape_use_issues(output: dict, point_stages: dict[str, int]) -> list[str]:
    issues: list[str] = []
    for s in output.get("segments", []):
        if isinstance(s, dict):
            issues.extend(_later_points(f"segment {s.get('from')}{s.get('to')}", _stage(s),
                                        [s.get("from"), s.get("to")], point_stages))
    for poly in output.get("polygons", []):
        if isinstance(poly, dict):
            issues.extend(_later_points(f"polygon {''.join(poly.get('vertices', []))}", _stage(poly),
                                        poly.get("vertices", []), point_stages))
    for c in output.get("circles", []):
        if isinstance(c, dict):
            issues.extend(_later_points(f"circle at {c.get('center')}", _stage(c), [c.get("center")], point_stages))
    return issues


def _mark_use_issues(output: dict, point_stages: dict[str, int]) -> list[str]:
    issues: list[str] = []
    for m in output.get("marks", []):
        if isinstance(m, dict):
            issues.extend(_later_points(f"mark at {m.get('vertex')}", _stage(m),
                                        [m.get("vertex"), m.get("from"), m.get("to")], point_stages))
    for entry in output.get("aux") or []:
        if isinstance(entry, dict):
            issues.extend(_later_points(f"construction {entry.get('recipe')}", _stage(entry),
                                        entry.get("args") or [], point_stages))
    return issues


def _curve_use_issues(output: dict, point_stages: dict[str, int]) -> list[str]:
    issues: list[str] = []
    curves = output.get("curves", [])
    for item in output.get("on_curves", []):
        if not isinstance(item, dict):
            continue
        index, name = item.get("curve"), item.get("point", "")
        if (isinstance(index, int) and 0 <= index < len(curves) and name in point_stages
                and _stage(curves[index]) > point_stages[name]):
            issues.append(f"point {name} is said to be on a curve that appears at a later stage")
    return issues


def _early_use_issues(output: dict) -> list[str]:
    """An element uses only points that exist by its own stage, and a point lies only on a curve drawn by then."""
    point_stages = {p.get("name", ""): _stage(p) for p in output.get("points", []) if isinstance(p, dict)}
    return [*_shape_use_issues(output, point_stages), *_mark_use_issues(output, point_stages),
            *_curve_use_issues(output, point_stages)]


def _stage_issues(output: dict, steps: list[str] | None, step_ids: list[str] | None,
                  max_frames: int = MAX_STAGES) -> list[str]:
    """Monotonic stages: every element belongs to a declared stage, each later stage adds something, an element uses
    only points that exist by its own stage, and the stages follow their steps' order."""
    stages = output.get("stages")
    if stages is None:
        stages = []
    if not isinstance(stages, list):
        return ["stages: a list of {stepId, caption} entries"]
    if len(stages) > MAX_STAGES:
        return [f"stages: at most {MAX_STAGES}"]
    issues = _stage_caption_problems(stages)
    if len(stages) > max_frames:
        issues.append(f"stages: at most {max_frames} frames for this explanation; merge the rest into earlier stages")
    if not stages:
        return issues + _unstaged_issues(output)
    if step_ids:
        issues.extend(_step_order_issues(stages, step_ids))
    issues.extend(_stage_content_issues(output, stages))
    issues.extend(_given_aux_issues(output))
    if step_ids and len(stages) - 1 > len(step_ids):
        issues.append("stages: one stage per step at most; a step drawn twice adds no new construction")
    issues.extend(_early_use_issues(output))
    return issues
