"""How well a laid-out scene's labels read, measured from the layout alone (ADR-016 C).

Each number counts one way a label fails a reader: it covers another label, a line runs through it, it was left out,
it was drawn crowded, it sits far from its point, or it leaves the sheet. The label placer is judged by these numbers
over a fixed set of scenes (server/fixtures/label_corpus.json), so a change to it shows what it gains and what it
breaks instead of fixing one figure at a time.
"""

from __future__ import annotations

import math
import time
from dataclasses import asdict, dataclass

from server.label_placing import PlacedLabel, SceneLayout

INK_HIT_MM = 0.2      # a stroke sample this close to a label's box runs through its text
FAR_NAME_MM = 7.0     # a point name whose centre is farther than this from its dot reads as unattached


@dataclass(frozen=True)
class LabelMetrics:
    overlap_mm2: float   # area two labels share (axis names included)
    ink_hits: int        # stroke samples under labels, the label's own stroke excluded
    dropped: int         # labels left out
    crowded: int         # labels drawn where no clear spot was found
    far_names: int       # point names far from their dot
    outside: int         # labels leaving the sheet
    millis: float = 0.0  # CPU time to lay the scene out (this thread only, so a busy machine does not count)

    def as_dict(self) -> dict:
        return asdict(self)


def _overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def _near(x: float, y: float, box: tuple[float, float, float, float]) -> bool:
    return math.hypot(max(box[0] - x, 0.0, x - box[2]), max(box[1] - y, 0.0, y - box[3])) < INK_HIT_MM


def _own(label: PlacedLabel, owner: str) -> bool:
    """Whether a stroke is the one the label names: its segment, its curve, its leader, or the arc of its angle."""
    if label.kind == "length":
        return owner in (f"segment:{label.owner}", f"leader:{label.owner}")
    if label.kind == "curve":
        return owner == label.owner
    if label.kind == "angle":
        return owner.startswith("mark:") and owner.split(":")[-1][:1] == label.owner[:1]
    return False


def measure(layout: SceneLayout, millis: float = 0.0) -> LabelMetrics:
    labels = [label for label in layout.labels if label.kind != "axis"]
    overlap = sum(_overlap(a.box, b.box) for i, a in enumerate(layout.labels) for b in layout.labels[i + 1:])
    ink = sum(1 for label in labels for owner, samples in layout.strokes if not _own(label, owner)
              for x, y in samples if _near(x, y, label.box))
    dots = dict(layout.points)
    far = sum(1 for label in labels if label.kind == "point" and label.owner in dots
              and math.dist(((label.box[0] + label.box[2]) / 2, (label.box[1] + label.box[3]) / 2),
                            dots[label.owner]) > FAR_NAME_MM)
    outside = sum(1 for label in labels if label.box[0] < -layout.left or label.box[1] < 0
                  or label.box[2] > layout.width or label.box[3] > layout.height)
    return LabelMetrics(round(overlap, 2), ink, len(layout.dropped), len(layout.notes), far, outside, round(millis, 1))


def measured(spec) -> tuple[SceneLayout, LabelMetrics]:
    from server.scene_drawing import layout_scene
    start = time.thread_time()
    layout = layout_scene(spec)
    return layout, measure(layout, (time.thread_time() - start) * 1000)


def total(metrics: list[LabelMetrics]) -> dict:
    keys = ("overlap_mm2", "ink_hits", "dropped", "crowded", "far_names", "outside", "millis")
    return {key: round(sum(getattr(m, key) for m in metrics), 2) for key in keys}
