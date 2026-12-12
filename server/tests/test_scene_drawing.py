"""Scene labels sit beside their own segment and clear of every point name (geometry hand audit, 2026-10-30)."""

import math
import unittest

from server.scene_drawing import (
    SceneAux,
    SceneCircle,
    SceneCurve,
    SceneMark,
    ScenePoint,
    ScenePolygon,
    SceneSegment,
    SceneSpec,
    SceneStage,
    frame_caption,
    label_problems,
    layout_scene,
)


def _box_gap(a, b) -> float:
    dx = max(b[0] - a[2], a[0] - b[2], 0.0)
    dy = max(b[1] - a[3], a[1] - b[3], 0.0)
    return math.hypot(dx, dy)


def _point_box_gap(x, y, box) -> float:
    return math.hypot(max(box[0] - x, 0.0, x - box[2]), max(box[1] - y, 0.0, y - box[3]))


def _point_segment_gap(p, a, b) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    t = 0.0 if length == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def _segment_gap(box, a, b) -> float:
    for corner in ((box[0], box[1]), (box[0], box[3]), (box[2], box[1]), (box[2], box[3])):
        if _point_segment_gap(corner, a, b) == 0:
            return 0.0
    gap = min(_point_box_gap(a[0], a[1], box), _point_box_gap(b[0], b[1], box))
    return min([gap] + [_point_segment_gap(corner, a, b) for corner in
                        ((box[0], box[1]), (box[0], box[3]), (box[2], box[1]), (box[2], box[3]))])


def _collinear_inside(inner, outer) -> bool:
    (a, b), (c, d) = inner, outer
    dx, dy = d[0] - c[0], d[1] - c[1]
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return False
    for p in (a, b):
        if abs((p[0] - c[0]) * dy - (p[1] - c[1]) * dx) / length > 0.3:
            return False
        along = ((p[0] - c[0]) * dx + (p[1] - c[1]) * dy) / (length * length)
        if not -0.02 <= along <= 1.02:
            return False
    return True


def _in_polygon(point, polygon) -> bool:
    inside = False
    for (x0, y0), (x1, y1) in zip(polygon, [*polygon[1:], polygon[0]]):
        if (y0 > point[1]) != (y1 > point[1]) and point[0] < x0 + (x1 - x0) * (point[1] - y0) / (y1 - y0):
            inside = not inside
    return inside


def misplaced_labels(layout) -> list[str]:
    """The geometric rule, measured from the layout alone: a length label's nearest segment is its own, and no
    label covers a point name. A leader label is tied to its own segment by the leader line, so it is exempt."""
    problems = []
    drawn = {name: (a, b) for name, a, b in layout.segments}
    lengths = [label for label in layout.labels if label.kind == "length" and not label.leader]
    for label in lengths:
        a, b = drawn[label.owner]
        own = _segment_gap(label.box, a, b)
        for other, (c, d) in drawn.items():
            if other == label.owner or _collinear_inside((c, d), (a, b)) or _collinear_inside((a, b), (c, d)):
                continue  # a length drawn on the same line leaves the same stroke
            if _segment_gap(label.box, c, d) < own - 0.05:
                problems.append(f"length label on {label.owner} is nearer {other} than its own segment")
    points = [label for label in layout.labels if label.kind == "point"]
    for label in layout.labels:
        for point in points:
            if label is not point and _box_gap(label.box, point.box) < 0.05:
                problems.append(f"{label.kind} label on {label.owner} covers the point label {point.owner}")
    return problems


def _centre(box):
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


class SceneLabelPlacementTests(unittest.TestCase):
    """The audit's figures rebuilt with public-style numbers: sphere, similar triangles, cylinder net, chords, curve."""

    def assert_clean(self, spec):
        layout = layout_scene(spec)
        self.assertEqual(misplaced_labels(layout), [])
        self.assertEqual(label_problems(layout), [])
        for label in layout.labels:
            self.assertGreaterEqual(label.box[0], -0.01, label.content)
            self.assertGreaterEqual(label.box[1], -0.01, label.content)
            self.assertLessEqual(label.box[2], layout.width + 0.01, label.content)
            self.assertLessEqual(label.box[3], layout.height + 0.01, label.content)
        return layout

    def test_a_diameter_beside_a_radius_keeps_the_two_lengths_apart(self):
        layout = self.assert_clean(SceneSpec(
            caption="구의 지름과 반지름",
            points=[ScenePoint(name="O", x="0", y="0"), ScenePoint(name="A", x="-2", y="0"),
                    ScenePoint(name="B", x="2", y="0")],
            segments=[SceneSegment(a="A", b="B", length="4"), SceneSegment(a="O", b="B", aux=True, length="2")],
            circles=[SceneCircle(center="O", radius="2")]))
        diameter = next(label for label in layout.labels if label.kind == "length" and label.owner == "AB")
        radius = next(label for label in layout.labels if label.kind == "length" and label.owner == "OB")
        a, b = next((a, b) for name, a, b in layout.segments if name == "AB")

        def side(label):
            x, y = _centre(label.box)
            return (x - a[0]) * (b[1] - a[1]) - (y - a[1]) * (b[0] - a[0])

        self.assertAlmostEqual(_centre(diameter.box)[0], (a[0] + b[0]) / 2, delta=1.5)  # the whole diameter, not AO
        self.assertLess(side(diameter) * side(radius), 0)  # each length on its own side of the shared line

    def test_a_base_length_leaves_the_small_triangle(self):
        layout = self.assert_clean(SceneSpec(
            caption="닮은 두 삼각형의 대응변",
            points=[ScenePoint(name="A", x="0", y="0"), ScenePoint(name="B", x="14/3", y="0"),
                    ScenePoint(name="C", x="0", y="4"), ScenePoint(name="D", x="6", y="0"),
                    ScenePoint(name="E", x="13", y="0"), ScenePoint(name="F", x="6", y="6")],
            segments=[SceneSegment(a="A", b="B", length="14/3"), SceneSegment(a="B", b="C"),
                      SceneSegment(a="C", b="A"), SceneSegment(a="D", b="E", length="7"),
                      SceneSegment(a="E", b="F"), SceneSegment(a="D", b="F")]))
        base = next(label for label in layout.labels if label.kind == "length" and label.owner == "AB")
        a, _ = next((a, b) for name, a, b in layout.segments if name == "AB")
        self.assertGreater(_centre(base.box)[1], a[1] + 1.0)  # below the base, outside the small triangle

    def test_a_width_label_never_lies_in_the_shaded_net_or_its_circles(self):
        layout = self.assert_clean(SceneSpec(
            caption="원기둥의 전개도",
            points=[ScenePoint(name="A", x="0", y="0"), ScenePoint(name="B", x="6*pi", y="0"),
                    ScenePoint(name="C", x="6*pi", y="5"), ScenePoint(name="D", x="0", y="5"),
                    ScenePoint(name="O1", x="3*pi", y="-3"), ScenePoint(name="O2", x="3*pi", y="8")],
            segments=[SceneSegment(a="A", b="B", length="6*pi"), SceneSegment(a="B", b="C", length="5"),
                      SceneSegment(a="C", b="D"), SceneSegment(a="D", b="A")],
            polygons=[ScenePolygon(vertices=["A", "B", "C", "D"], shade=True)],
            circles=[SceneCircle(center="O1", radius="3"), SceneCircle(center="O2", radius="3")]))
        width = next(label for label in layout.labels if label.kind == "length" and label.owner == "AB")
        x, y = _centre(width.box)
        self.assertFalse(any(_in_polygon((x, y), list(polygon)) for polygon in layout.shaded))
        self.assertFalse([circle for circle in layout.circles if math.dist((x, y), circle[:2]) < circle[2] - 0.5])

    def test_chord_lengths_stay_on_their_own_chords_and_off_the_point_names(self):
        layout = self.assert_clean(SceneSpec(
            caption="원의 평행한 두 현 사이의 거리",
            points=[ScenePoint(name="O", x="0", y="0"), ScenePoint(name="A", x="-12", y="5"),
                    ScenePoint(name="B", x="12", y="5"), ScenePoint(name="C", x="-5", y="12"),
                    ScenePoint(name="D", x="5", y="12"), ScenePoint(name="M", x="0", y="5", aux=True),
                    ScenePoint(name="N", x="0", y="12", aux=True)],
            segments=[SceneSegment(a="A", b="B", length="24"), SceneSegment(a="C", b="D", length="10"),
                      SceneSegment(a="O", b="N", aux=True, length="12"), SceneSegment(a="O", b="M", aux=True, length="5"),
                      SceneSegment(a="O", b="A", aux=True, length="13"), SceneSegment(a="O", b="C", aux=True, length="13")],
            circles=[SceneCircle(center="O", radius="13")]))
        lengths = [label for label in layout.labels if label.kind == "length"]
        for i, first in enumerate(lengths):
            for second in lengths[i + 1:]:
                self.assertGreater(_box_gap(first.box, second.box), 0.0)  # no two length labels touch
        for text, reason in layout.dropped:
            self.assertTrue(reason)  # a label left out says why

    def test_a_curve_label_lands_away_from_the_points_on_the_curve(self):
        layout = self.assert_clean(SceneSpec(
            caption="포물선과 그 위의 점",
            points=[ScenePoint(name="P", x="-4", y="4"), ScenePoint(name="Q", x="4", y="4")],
            curves=[SceneCurve(expr="x^2/4", start="-4", end="4", label="y=x^2/4")]))
        curve = next(label for label in layout.labels if label.kind == "curve")
        for name, (x, y) in layout.points:
            self.assertGreater(_point_box_gap(x, y, curve.box), 4.0, f"curve label sits on point {name}")

    def test_a_label_with_no_room_is_dropped_with_its_reason(self):
        layout = layout_scene(SceneSpec(
            points=[ScenePoint(name="A", x="0", y="0"), ScenePoint(name="B", x="4", y="0")],
            segments=[SceneSegment(a="A", b="B", length="1" * 60)]))
        self.assertFalse([label for label in layout.labels if label.kind == "length"])
        self.assertTrue(layout.dropped)
        self.assertTrue(all(reason for _, reason in layout.dropped))


class StagedSceneTests(unittest.TestCase):
    """Frames of one evolving figure share an extent and every label box, so the figure grows without jumping."""

    def staged(self, frame: int) -> SceneSpec:
        return SceneSpec(
            schemaVersion="3", caption="코사인법칙을 쓰는 삼각형", frame=frame,
            stages=[SceneStage(stepId="", caption="주어진 삼각형"),
                    SceneStage(stepId="s1", caption="변을 그린다"),
                    SceneStage(stepId="s2", caption="수선의 발을 잡는다")],
            points=[ScenePoint(name="A", x="0", y="0"),
                    ScenePoint(name="B", x="8", y="0"),
                    ScenePoint(name="C", x="5/2", y="5*sqrt(3)/2")],
            segments=[SceneSegment(a="A", b="B", length="8", stage=0),
                      SceneSegment(a="A", b="C", length="5", stage=0),
                      SceneSegment(a="B", b="C", length="7", stage=1)],
            marks=[SceneMark(kind="angle", vertex="A", a="B", b="C", value="60", stage=0)],
            aux=[SceneAux(recipe="altitude", args=["C", "A", "B"], name="H", stage=2)])

    def box_of(self, layout, owner):
        return next(label.box for label in layout.labels if label.kind == "length" and label.owner == owner)

    def test_frames_share_the_extent_and_the_label_boxes(self):
        frames = [layout_scene(self.staged(k)) for k in range(3)]
        self.assertEqual(len({(frame.width, frame.height) for frame in frames}), 1)
        ab = [self.box_of(frame, "AB") for frame in frames]
        self.assertEqual(ab[0], ab[1])
        self.assertEqual(ab[1], ab[2])
        self.assertNotIn("BC", {label.owner for label in frames[0].labels})
        self.assertIn("BC", {label.owner for label in frames[1].labels})

    def test_only_the_current_stage_is_highlighted(self):
        frames = [layout_scene(self.staged(k)) for k in range(3)]
        self.assertNotIn("#B45309", frames[0].content)
        self.assertIn("#B45309", frames[1].content)  # BC, new at stage 1
        self.assertIn("dash", frames[2].content)  # the altitude stays dashed
        self.assertGreater(frames[2].content.count("#B45309"), 0)

    def test_every_frame_keeps_its_labels_clear(self):
        for k in range(3):
            layout = layout_scene(self.staged(k))
            self.assertEqual(label_problems(layout), [], f"frame {k}")

    def test_a_stage_frame_prints_its_own_caption(self):
        self.assertEqual(frame_caption(self.staged(1)), "변을 그린다")
        self.assertEqual(frame_caption(self.staged(0)), "")
        no_caption = self.staged(2).model_copy(update={"stages": [SceneStage(stepId="", caption="그림"),
                                                                  SceneStage(stepId="s1", caption=""),
                                                                  SceneStage(stepId="s2", caption="")]})
        self.assertEqual(frame_caption(no_caption), "2단계 그림")

    def test_a_frame_outside_the_stages_is_rejected(self):
        with self.assertRaises(ValueError):
            self.staged(3)


class EqualScaleTests(unittest.TestCase):
    """An equilateral triangle drawn side by side on a tangent graph came out flat when the graph filled its box
    (2022 CSAT review, 공통 11, 2026-12-13): a closed path of segments keeps one scale for x and y."""

    def test_a_triangle_of_segments_on_a_graph_keeps_its_sides_equal(self):
        spec = SceneSpec(axes=True, points=[
            ScenePoint(name="O", x="0", y="0"), ScenePoint(name="A", x="-sqrt(3)/3", y="-1"),
            ScenePoint(name="B", x="sqrt(3)/3", y="1"), ScenePoint(name="C", x="sqrt(3)", y="-1")],
            segments=[SceneSegment(a="A", b="B"), SceneSegment(a="B", b="C"), SceneSegment(a="A", b="C")],
            curves=[SceneCurve(expr="tan(sqrt(3)*pi*x/4)", start="-1.05", end="1.05")])
        drawn = dict(layout_scene(spec).points)
        sides = [math.dist(drawn[a], drawn[b]) for a, b in ("AB", "BC", "AC")]
        self.assertAlmostEqual(min(sides) / max(sides), 1.0, places=2)
        self.assertGreater(min(sides), 20)  # the tall branches of the tangent no longer shrink the triangle


if __name__ == "__main__":
    unittest.main()
