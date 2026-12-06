"""Conics read from their equations, and the scene check placing points on them exactly."""

import unittest

import sympy as sp
from conics import read_conic, stated_conics
from scene import check_scene


def scene(curve: str, points: list[dict], on: list[int] | None = None, segments: list[dict] | None = None) -> dict:
    return {"draw": True, "caption": "", "axes": True, "stages": [],
            "points": [{"name": p["name"], "x": p["x"], "y": p["y"], "aux": False, "show_coordinates": False,
                        "stage": 0} for p in points],
            "segments": segments or [], "polygons": [], "circles": [],
            "curves": [{"expr": curve, "from": "-5", "to": "5", "label": "", "aux": False, "stage": 0}],
            "regions": [], "marks": [], "aux": [],
            "on_curves": [{"point": points[i]["name"], "curve": 0} for i in (on or [])]}


class ReadConicTests(unittest.TestCase):
    def test_textbook_equations_read_into_their_parameters(self):
        cases = {
            "x^2/9-y^2/16=1": ("hyperbola", "x", "0", "0", "3", "4"),
            "y^2/4-x^2=1": ("hyperbola", "y", "0", "0", "2", "1"),
            "x^2/36+y^2/9=1": ("ellipse", "x", "0", "0", "6", "3"),
            "(x-1)^2+4*(y+2)^2=4": ("ellipse", "x", "1", "-2", "2", "1"),
        }
        for equation, (kind, axis, h, k, a, b) in cases.items():
            with self.subTest(equation=equation):
                conic = read_conic(equation)
                self.assertEqual((conic.kind, conic.axis), (kind, axis))
                self.assertEqual(tuple(sp.sympify(v) for v in (conic.h, conic.k, conic.a, conic.b)),
                                 tuple(sp.sympify(v) for v in (h, k, a, b)))
        parabola = read_conic("y^2=8*x")
        self.assertEqual((parabola.kind, parabola.axis, parabola.p), ("parabola", "x", 2))
        up = read_conic("x^2=-4*(y-3)")
        self.assertEqual((up.kind, up.axis, up.k, up.p), ("parabola", "y", 3, -1))

    def test_functions_and_other_curves_are_not_conics(self):
        # 2027 수능 기하 26 states its ellipse with letters; reading it once failed the whole solution
        self.assertEqual(stated_conics(["x^2/a^2+y^2/b^2=1", "x^2/(4*k)+y^2/k=1"]), [])
        for equation in ("y=x^2", "x^2+3*x", "x*y=1", "x^3+y^2=1", "x^2+y^2=-1", "x^2/a^2+y^2/b^2=1"):
            with self.subTest(equation=equation):
                self.assertIsNone(read_conic(equation))

    def test_stated_conics_come_from_facts_and_step_math(self):
        found = stated_conics(["x^2/9-y^2/16=1", "c^2=a^2+b^2, c=5", "y^2=8*x and x=2"])
        self.assertEqual(sorted(c.kind for c in found), ["hyperbola", "parabola"])


class SceneConicTests(unittest.TestCase):
    def test_a_focus_and_a_point_on_the_hyperbola_are_placed_exactly(self):
        # The model placed F a little off (5.02, 0) and P at y = 5.3 instead of 16/3
        output = scene("x^2/9-y^2/16=1", [{"name": "F", "x": "5.02", "y": "0"}, {"name": "P", "x": "5", "y": "5.3"}],
                       on=[1], segments=[{"from": "P", "to": "F", "aux": False, "length": "16/3", "stage": 0}])
        checked = check_scene(output, conics=stated_conics(["x^2/9-y^2/16=1"]), given="쌍곡선의 점근선")
        points = {p["name"]: (p["x"], p["y"]) for p in checked["points"]}
        self.assertEqual(points["F"], ("5", "0"))
        self.assertEqual(points["P"], ("5", "16/3"))  # and the printed length PF = 16/3 now holds
        self.assertTrue(checked["curves"][0]["guides"])
        self.assertIn("placed P exactly on the conic", checked["auto_fixed"])

    def test_a_conic_the_problem_does_not_state_is_refused(self):
        output = scene("x^2/4-y^2=1", [{"name": "A", "x": "2", "y": "0"}])
        with self.assertRaises(Exception) as caught:
            check_scene(output, conics=stated_conics(["x^2/9-y^2/16=1"]))
        self.assertIn("not a parabola, ellipse or hyperbola the problem", " ".join(caught.exception.details))

    def test_the_stored_scene_draws_the_conic_whole_with_its_directrix(self):
        from server.scene_drawing import layout_scene, scene_from_stage
        output = scene("y^2=8*x", [{"name": "F", "x": "2", "y": "0"}, {"name": "P", "x": "2", "y": "4.1"}], on=[1])
        checked = check_scene(output, conics=stated_conics(["y^2=8*x"]), steps=["준선까지의 거리와 같다"])
        spec = scene_from_stage(checked)
        self.assertEqual((len(spec.curves), len(spec.conics)), (0, 1))
        self.assertEqual((spec.conics[0].kind, spec.conics[0].p, spec.conics[0].directrix), ("parabola", "2", True))
        self.assertGreaterEqual(layout_scene(spec).content.count("curve.move"), 2)


if __name__ == "__main__":
    unittest.main()
