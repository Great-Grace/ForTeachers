"""Conic figures from the template: exact special points, and the renderer draws the whole curve."""

import unittest

import sympy as sp

from server.conic_template import ConicTemplateError, conic_scene, distance
from server.scene_drawing import SceneSpec, conic_runs, layout_scene


class ConicTemplateTests(unittest.TestCase):
    def test_a_hyperbola_point_differs_from_the_foci_by_2a(self):
        # x^2/9 - y^2/16 = 1: foci (±5, 0)
        scene = conic_scene({"conic": {"kind": "hyperbola", "a": "3", "b": "4", "asymptotes": True},
                             "points": [{"name": "F", "at": "focus"}, {"name": "G", "at": "focus", "index": 2},
                                        {"name": "P", "on": "x", "value": "5"}],
                             "segments": [{"a": "P", "b": "F"}, {"a": "P", "b": "G"}], "axes": True})
        points = {p["name"]: (p["x"], p["y"]) for p in scene["points"]}
        self.assertEqual(points["F"], ("5", "0"))
        self.assertEqual(points["P"], ("5", "16/3"))
        self.assertEqual(sp.simplify(distance(scene, "P", "G") - distance(scene, "P", "F")), 6)

    def test_a_parabola_point_is_as_far_from_the_focus_as_from_the_directrix(self):
        # y^2 = 8x: focus (2, 0), directrix x = -2
        scene = conic_scene({"conic": {"kind": "parabola", "p": "2", "directrix": True},
                             "points": [{"name": "F", "at": "focus"}, {"name": "P", "on": "y", "value": "4"},
                                        {"name": "H", "foot_on_directrix": "P"}],
                             "segments": [{"a": "P", "b": "F"}, {"a": "P", "b": "H"}], "axes": True})
        self.assertEqual(distance(scene, "P", "F"), distance(scene, "P", "H"))
        self.assertEqual(distance(scene, "P", "F"), 4)

    def test_an_ellipse_point_sums_to_2a_with_its_foci(self):
        # x^2/36 + y^2/9 = 1 (a recorded figure drew it as 3*sqrt(1-x^2/36) and its negative)
        scene = conic_scene({"conic": {"kind": "ellipse", "a": "6", "b": "3"},
                             "points": [{"name": "F", "at": "focus"}, {"name": "G", "at": "focus", "index": 2},
                                        {"name": "P", "on": "x", "value": "2", "sign": -1}]})
        points = {p["name"]: (p["x"], p["y"]) for p in scene["points"]}
        self.assertEqual(points["F"], ("3*sqrt(3)", "0"))
        # sympy leaves the nested radicals unsimplified; 50 digits settle it
        self.assertLess(abs(sp.N(distance(scene, "P", "F") + distance(scene, "P", "G") - 12, 50)), sp.Float("1e-40"))

    def test_a_parabola_on_the_y_axis_and_a_shifted_hyperbola(self):
        up = conic_scene({"conic": {"kind": "parabola", "axis": "y", "p": "1", "h": "1", "k": "-2"},
                          "points": [{"name": "F", "at": "focus"}, {"name": "A", "at": "vertex"}]})
        self.assertEqual([(p["x"], p["y"]) for p in up["points"]], [("1", "-1"), ("1", "-2")])
        tall = conic_scene({"conic": {"kind": "hyperbola", "axis": "y", "a": "2", "b": "1", "k": "1"},
                            "points": [{"name": "F", "at": "focus"}]})
        self.assertEqual((tall["points"][0]["x"], tall["points"][0]["y"]), ("0", "1 + sqrt(5)"))

    def test_impossible_placements_are_refused(self):
        with self.assertRaises(ConicTemplateError):  # x = 1 is inside the hyperbola's gap
            conic_scene({"conic": {"kind": "hyperbola", "a": "3", "b": "4"}, "points": [{"name": "P", "on": "x", "value": "1"}]})
        with self.assertRaises(ConicTemplateError):
            conic_scene({"conic": {"kind": "ellipse", "a": "2", "b": "1"},
                         "points": [{"name": "P", "at": "center"}, {"name": "H", "foot_on_directrix": "P"}]})

    def test_the_renderer_draws_both_branches_the_oval_and_the_guides(self):
        hyperbola = SceneSpec.model_validate(conic_scene({
            "conic": {"kind": "hyperbola", "a": "3", "b": "4", "asymptotes": True},
            "points": [{"name": "F", "at": "focus"}, {"name": "P", "on": "x", "value": "5"}], "axes": True}))
        runs = conic_runs(hyperbola.conics[0], [(5.0, 0.0), (5.0, 16 / 3)])
        self.assertEqual(len(runs), 2)  # two branches
        self.assertTrue(all(abs(x * x / 9 - y * y / 16 - 1) < 1e-9 for run in runs for x, y in run))
        content = layout_scene(hyperbola).content
        self.assertGreaterEqual(content.count("curve.move"), 4)  # two branches and two asymptotes
        oval = SceneSpec.model_validate(conic_scene({"conic": {"kind": "ellipse", "a": "6", "b": "3"},
                                                     "points": [{"name": "F", "at": "focus"}]}))
        ring = conic_runs(oval.conics[0], [])[0]
        self.assertAlmostEqual(ring[0][0], ring[-1][0])  # closed
        self.assertIn("curve.move", layout_scene(oval).content)
        parabola = SceneSpec.model_validate(conic_scene({
            "conic": {"kind": "parabola", "p": "2", "directrix": True},
            "points": [{"name": "F", "at": "focus"}, {"name": "P", "on": "y", "value": "4"}], "axes": True}))
        self.assertGreaterEqual(layout_scene(parabola).content.count("curve.move"), 2)  # curve and directrix


if __name__ == "__main__":
    unittest.main()
