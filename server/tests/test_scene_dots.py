"""Open dots, dots without a name, tick numbers and axis names (2022 CSAT review of a worksheet's drawings, 2026-12-13):
a limit graph needs hollow dots where the function only approaches a value, and the numbers on its axes instead of
letters the explanation never uses."""

import unittest

from server.scene_drawing import SceneCurve, ScenePoint, SceneSegment, SceneSpec, label_problems, layout_scene
from server.scene_spec import scene_from_stage


def limit_graph() -> SceneSpec:
    """y=x+2 up to an open end at (-1, 1), f(-1)=0, y=-x on (-1, 1], y=3 from an open end at (1, 3)."""
    return SceneSpec(axes=True, points=[
        ScenePoint(name="P1", x="-1", y="1", named=False, open=True),
        ScenePoint(name="P2", x="-1", y="0", named=False),
        ScenePoint(name="P3", x="1", y="-1", named=False),
        ScenePoint(name="P4", x="1", y="3", named=False, open=True)],
        curves=[SceneCurve(expr="x+2", start="-3", end="-1"), SceneCurve(expr="-x", start="-1", end="1"),
                SceneCurve(expr="3", start="1", end="3")])


class SceneDotTests(unittest.TestCase):
    def test_an_open_dot_is_hollow_and_a_closed_dot_is_filled(self):
        content = layout_scene(limit_graph()).content
        self.assertEqual(content.count("fill: white"), 2)
        self.assertEqual(content.count("circle(radius: 0.6mm"), 2)

    def test_dots_without_a_name_print_no_letter_but_tick_numbers_on_the_axes(self):
        layout = layout_scene(limit_graph())
        self.assertFalse([label for label in layout.labels if label.kind == "point"])
        ticks = sorted(label.owner for label in layout.labels if label.kind == "tick")
        self.assertEqual(ticks, ["x:1", "x:\u22121", "y:1", "y:3", "y:\u22121"])
        self.assertEqual(label_problems(layout), [])

    def test_a_named_point_keeps_its_letter_and_draws_no_ticks(self):
        spec = SceneSpec(axes=True, points=[ScenePoint(name="A", x="2", y="1"), ScenePoint(name="B", x="0", y="0")],
                         segments=[SceneSegment(a="A", b="B")])
        layout = layout_scene(spec)
        self.assertEqual(sorted(label.owner for label in layout.labels if label.kind == "point"), ["A", "B"])
        self.assertFalse([label for label in layout.labels if label.kind == "tick"])

    def test_an_unnamed_point_on_a_curve_shows_only_its_coordinates(self):
        stage = {"draw": True, "axes": True, "points": [{"name": "A", "x": "1", "y": "1", "show_coordinates": True,
                                                         "named": False}],
                 "curves": [{"expr": "x^2", "from": "-2", "to": "2"}], "on_curves": [{"point": "A", "curve": 0}]}
        layout = layout_scene(scene_from_stage(stage))
        (label,) = [label for label in layout.labels if label.kind == "point"]
        self.assertIn("$(1, 1)$", label.content)
        self.assertIn('{ ""; ', label.content)  # no name before the coordinates

    def test_a_velocity_graph_names_its_axes_t_and_v(self):
        stage = {"draw": True, "axes": True, "axis_names": ["t", "v"], "points": [],
                 "curves": [{"expr": "x^2-4*x", "from": "-1", "to": "5"}]}
        content = layout_scene(scene_from_stage(stage)).content
        self.assertIn("$t$", content)
        self.assertIn("$v$", content)
        self.assertNotIn("$x$", content)

    def test_tick_and_coordinate_numbers_are_typeset_as_math(self):
        """A fraction is stacked and a minus is a minus: 6/5 and -12/5 printed as plain text (render sheet)."""
        spec = SceneSpec(axes=True, points=[ScenePoint(name="P", x="-12/5", y="6/5", named=False),
                                            ScenePoint(name="Q", x="2", y="-4/5", named=False, showCoordinates=True)],
                         curves=[SceneCurve(expr="-x/2", start="-4", end="4")])
        content = layout_scene(spec).content
        self.assertIn("$-frac(12, 5)$", content)
        self.assertIn("$frac(6, 5)$", content)
        self.assertIn("$(2, -frac(4, 5))$", content)
        self.assertNotIn('"-12/5"', content)

    def test_the_origin_sits_in_a_corner_of_the_axes(self):
        layout = layout_scene(limit_graph())
        (origin,) = [label for label in layout.labels if label.owner == "origin"]
        axes = {owner: samples for owner, samples in layout.strokes if owner in ("axis:x", "axis:y")}
        ax_y, ax_x = axes["axis:x"][0][1], axes["axis:y"][0][0]
        centre = ((origin.box[0] + origin.box[2]) / 2, (origin.box[1] + origin.box[3]) / 2)
        self.assertLess(abs(centre[0] - ax_x), 2.5)
        self.assertLess(abs(centre[1] - ax_y), 3.0)

    def test_tick_numbers_touch_no_line_dot_or_mark(self):
        """Two lines and the dots where they cross the grid: no tick number sits on a stroke other than its axis."""
        spec = SceneSpec(axes=True, points=[ScenePoint(name="P1", x="-12/5", y="6/5", named=False),
                                            ScenePoint(name="P2", x="1", y="3", named=False)],
                         curves=[SceneCurve(expr="-x/2", start="-4", end="3"),
                                 SceneCurve(expr="x+2", start="-4", end="2")])
        layout = layout_scene(spec)
        ticks = [label for label in layout.labels if label.kind == "tick"]
        self.assertTrue(ticks)
        for label in ticks:
            for owner, samples in layout.strokes:
                if owner.startswith(("axis:", "guide")):
                    continue
                inside = [(x, y) for x, y in samples
                          if label.box[0] - 0.2 <= x <= label.box[2] + 0.2 and label.box[1] - 0.2 <= y <= label.box[3] + 0.2]
                self.assertFalse(inside, f"{label.owner} touches {owner}")
            for _name, (x, y) in layout.points:
                self.assertFalse(label.box[0] <= x <= label.box[2] and label.box[1] <= y <= label.box[3])


if __name__ == "__main__":
    unittest.main()
