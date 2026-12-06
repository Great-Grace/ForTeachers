"""Removing what the steps do not tie instead of asking the model again: a prime renamed to the steps' name, the
untied additions dropped with a note each, and the stages renumbered after one empties."""

from __future__ import annotations

from scene_geometry import _circle_values, _coords, _segment_key, _stage
from scene_schema import DRAWABLES
from scene_steps import _mentions, _scene_name_for, _step_names
from scene_ties import _structural_points, _tie_report


def _with_names(items: list, keys: tuple[str, ...], fix) -> list[dict]:
    """Each item with the point names under `keys` passed through `fix`."""
    return [{**item, **{key: fix(item.get(key, "")) for key in keys}} for item in items]


def _rename_points(output: dict, renames: dict[str, str], notes: list[str]) -> dict:
    """The scene with a point renamed wherever it appears, so the drawing keeps every coordinate it had."""
    if not renames:
        return output
    fix = lambda value: renames.get(value, value)
    notes.extend(f"renamed {old} to {new} as the steps name it" for old, new in renames.items())
    renamed = {
        **output,
        "points": _with_names(output.get("points", []), ("name",), fix),
        "segments": _with_names(output.get("segments", []), ("from", "to"), fix),
        "polygons": [{**p, "vertices": [fix(v) for v in p.get("vertices", [])]} for p in output.get("polygons", [])],
        "circles": _with_names(output.get("circles", []), ("center",), fix),
        "marks": _with_names(output.get("marks", []), ("vertex", "from", "to"), fix),
        "on_curves": _with_names(output.get("on_curves", []), ("point",), fix),
        "aux": [{**a, "args": [fix(arg) for arg in a.get("args", [])]} for a in output.get("aux") or []
                if isinstance(a, dict)],
    }
    return renamed


# What dropping untied elements may remove without asking the model again: its own auxiliary decoration (an
# auxiliary point, line, circle, curve or construction no step names or uses), what hung on it, and a prime renamed to
# the steps' name. A drawn, non-auxiliary point no step names is not here: the steps may call it by another name.
DECORATION_NOTES = ("no step names it or uses its value", "no step names it or uses its length",
                    "no step names it or uses its radius", "no step or the problem uses its label",
                    "no step asks for it", "is not drawn", "as the steps name it")


def decoration_note(note: str) -> bool:
    return isinstance(note, str) and note.startswith(("dropped ", "renamed ")) and note.endswith(DECORATION_NOTES)


def _rename_primes(output: dict, steps: list[str]) -> tuple[dict, list[str]]:
    """Rename a primed point the steps call by its plain name, or a plain point the steps prime, so the figure and
    the explanation use one name. Returns the scene and notes of what changed."""
    if not steps:
        return output, []
    names = {p.get("name", "") for p in output.get("points", []) if isinstance(p, dict)}
    renames: dict[str, str] = {}
    for name in sorted(names):
        if not name:
            continue
        wanted = _scene_name_for(name, names, steps)
        if wanted != name and wanted not in names and wanted not in renames.values():
            renames[name] = wanted
    notes: list[str] = []
    return _rename_points(output, renames, notes), notes


def _point_drop_reason(p: dict, report: dict, told: list[str], prune: bool, structural: set[str],
                       only_stage: int | None) -> str:
    """Why a point of the judged stage goes, or \"\" when it stays."""
    name = p.get("name", "")
    if p.get("aux") and name not in report["points"]:
        return "no step names it or uses its value"
    if only_stage and only_stage > 0 and not p.get("aux") and not _mentions(name, told):
        return f"stage {only_stage} does not name it"
    if not p.get("aux") and prune and name not in structural:
        return "no step or the problem names it"
    return ""


def _kept_points(output: dict, mine, report: dict, told: list[str], prune: bool, structural: set[str],
                 only_stage: int | None, notes: list[str]) -> list[dict]:
    kept = []
    for p in output.get("points", []):
        if not isinstance(p, dict):
            continue
        reason = _point_drop_reason(p, report, told, prune, structural, only_stage) if mine(p) else ""
        if reason:
            notes.append(f"dropped point {p.get('name', '')}: {reason}")
            continue
        kept.append(p)
    return kept


def _without_stray_coordinates(kept_points: list[dict], kept_on_curves: list[dict]) -> list[dict]:
    """Coordinates are printed only for a point still on a kept curve."""
    on_curve_names = {item["point"] for item in kept_on_curves}
    return [{**p, "show_coordinates": False} if p.get("show_coordinates") and p.get("name") not in on_curve_names
            else p for p in kept_points]


def _kept_segments(output: dict, mine, names: set[str], report: dict, notes: list[str]) -> list[dict]:
    kept = []
    for s in output.get("segments", []):
        if not isinstance(s, dict):
            continue
        key = _segment_key(s)
        if not mine(s):
            kept.append(s)
            continue
        if not key <= names:
            notes.append(f"dropped segment {s.get('from')}{s.get('to')}: a point it joins is not drawn")
            continue
        if s.get("aux") and key not in report["segments"]:
            notes.append(f"dropped segment {s.get('from')}{s.get('to')}: no step names it or uses its length")
            continue
        kept.append(s)
    return kept


def _kept_polygons(output: dict, mine, names: set[str], notes: list[str]) -> list:
    kept = []
    for poly in output.get("polygons", []):
        vertices = poly.get("vertices", []) if isinstance(poly, dict) else []
        if isinstance(poly, dict) and not mine(poly):
            kept.append(poly)
            continue
        if not set(vertices) <= names or len(vertices) < 3:
            notes.append(f"dropped polygon {''.join(vertices)}: a vertex it joins is not drawn")
            continue
        kept.append(poly)
    return kept


def _kept_marks(output: dict, mine, names: set[str], notes: list[str]) -> list[dict]:
    kept = []
    for m in output.get("marks", []):
        if isinstance(m, dict) and not mine(m):
            kept.append(m)
            continue
        if not isinstance(m, dict) or not {m.get("vertex", ""), m.get("from", ""), m.get("to", "")} <= names:
            notes.append(f"dropped mark {m.get('kind') if isinstance(m, dict) else ''}: a point it uses is not drawn")
            continue
        kept.append(m)
    return kept


def _kept_circles(output: dict, mine, names: set[str], report: dict, notes: list[str]) -> list:
    kept = []
    for i, c in enumerate(output.get("circles", [])):
        if isinstance(c, dict) and not mine(c):
            kept.append(c)
            continue
        if c.get("center", "") not in names:
            notes.append(f"dropped circle centred at {c.get('center')}: its centre is not drawn")
            continue
        if c.get("aux") and i not in report["circles"]:
            notes.append(f"dropped circle centred at {c.get('center')}: no step names it or uses its radius")
            continue
        kept.append(c)
    return kept


def _kept_curves(output: dict, mine, report: dict, notes: list[str]) -> tuple[list, dict[int, int]]:
    """The curves kept, and where each kept curve's old index now points."""
    curve_index: dict[int, int] = {}
    kept = []
    for i, c in enumerate(output.get("curves", [])):
        if not mine(c):
            curve_index[i] = len(kept)
            kept.append(c)
            continue
        if c.get("aux") and i not in report["curves"]:
            notes.append(f"dropped curve {i}: no step or the problem uses its label")
            continue
        curve_index[i] = len(kept)
        kept.append(c)
    return kept, curve_index


def _kept_on_curves(output: dict, names: set[str], curve_index: dict[int, int], notes: list[str]) -> list[dict]:
    kept = []
    for item in output.get("on_curves", []):
        if not isinstance(item, dict) or item.get("point", "") not in names or item.get("curve") not in curve_index:
            notes.append(f"dropped on_curves {item.get('point') if isinstance(item, dict) else ''}: its point or "
                         f"curve is not drawn")
            continue
        kept.append({**item, "curve": curve_index[item["curve"]]})
    return kept


def _kept_aux(aux: list[dict], mine, names: set[str], report: dict, notes: list[str]) -> list[dict]:
    kept = []
    for i, entry in enumerate(aux):
        if not isinstance(entry, dict):
            continue
        if not mine(entry):
            kept.append(entry)
            continue
        if i not in report["recipes"]:
            notes.append(f"dropped construction {entry.get('recipe')}: no step asks for it")
            continue
        if not set(entry.get("args") or []) <= names:
            notes.append(f"dropped construction {entry.get('recipe')}: a point it uses is not drawn")
            continue
        kept.append(entry)
    return kept


def _drop_untied(output: dict, aux: list[dict], steps: list[str], given: str = "",
                 only_stage: int | None = None) -> tuple[dict, list[str]]:
    """The scene with only the untied additions removed, and a note for each. The rest of a valid figure stays: one
    decorative point must not cost the student the whole drawing. With `only_stage`, only that stage's additions are
    judged against that stage's step, so a later stage cannot justify what an earlier one draws."""
    if only_stage == 0:
        return output, []  # the problem's own figure is never trimmed; a hard failure sends the scene to salvage
    report = _tie_report(output, aux, steps, given, allow_given=only_stage is None)
    notes: list[str] = []
    mine = lambda item: only_stage is None or _stage(item) == only_stage
    points = _coords(output)
    told = [*steps, given] if given else list(steps)
    # A point name is available to prune against when a step or the problem uses point names, or when the figure
    # has a circle whose tangency points are worth keeping. A generic two-triangle figure with no names at all is
    # left whole: its points are the problem's shape, not additions.
    prune = bool(_step_names(told)) or bool(_circle_values(output))
    structural = _structural_points(output, report, steps, given, points) if prune else set(points)
    kept_points = _kept_points(output, mine, report, told, prune, structural, only_stage, notes)
    names = {p.get("name", "") for p in kept_points}
    kept_segments = _kept_segments(output, mine, names, report, notes)
    kept_polygons = _kept_polygons(output, mine, names, notes)
    kept_marks = _kept_marks(output, mine, names, notes)
    kept_circles = _kept_circles(output, mine, names, report, notes)
    kept_curves, curve_index = _kept_curves(output, mine, report, notes)
    kept_on_curves = _kept_on_curves(output, names, curve_index, notes)
    cleaned = {
        **output,
        "points": _without_stray_coordinates(kept_points, kept_on_curves),
        "segments": kept_segments,
        "polygons": kept_polygons,
        "circles": kept_circles,
        "curves": kept_curves,
        "marks": kept_marks,
        "on_curves": kept_on_curves,
        "aux": _kept_aux(aux, mine, names, report, notes),
    }
    if notes:
        cleaned["dropped"] = notes
    return cleaned, notes


def _renumbered(items: list, mapping: dict[int, int]) -> list:
    """The items with their stage numbers moved to the stages that are left."""
    return [{**item, "stage": mapping[item.get("stage", 0)]}
            if isinstance(item, dict) and item.get("stage", 0) in mapping else item for item in items]


def _compact_stages(output: dict) -> dict:
    """After a repair drops every element of a stage, that stage is gone: later stages move up one so the frames keep
    a contiguous 0..k numbering."""
    stages = output.get("stages")
    if not isinstance(stages, list) or len(stages) < 2:
        return output
    present = {_stage(item) for kind in DRAWABLES for item in output.get(kind) or [] if isinstance(item, dict)}
    keep = [0, *(k for k in range(1, len(stages)) if k in present)]
    if len(keep) == len(stages):
        return output
    mapping = {old: new for new, old in enumerate(keep)}
    moved = {**output, "stages": [stages[k] for k in keep]}
    for kind in DRAWABLES:
        moved[kind] = _renumbered(output.get(kind) or [], mapping)
    return moved
