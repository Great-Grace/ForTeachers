"""Tests for the auxiliary line constructions added to explanation scenes."""

import unittest

from server.diagrams import render
from server.geometry_aux import (
    add_altitude,
    add_centroid,
    add_external_tangents,
    add_incircle,
    add_median,
)
from server.scene_drawing import (
    SceneAux,
    SceneCircle,
    ScenePoint,
    ScenePolygon,
    SceneSegment,
    SceneSpec,
    scene_from_stage,
    typst_scene,
)


def triangle_scene() -> SceneSpec:
    return SceneSpec(
        caption="기본 삼각형",
        points=[
            ScenePoint(name="A", x="0", y="4"),
            ScenePoint(name="B", x="0", y="0"),
            ScenePoint(name="C", x="3", y="0"),
        ],
        segments=[
            SceneSegment(a="A", b="B"),
            SceneSegment(a="B", b="C"),
            SceneSegment(a="C", b="A"),
        ],
        polygons=[ScenePolygon(vertices=["A", "B", "C"])],
    )


class GeometryAuxTests(unittest.TestCase):
    def test_add_altitude(self):
        spec = triangle_scene()
        # Drop altitude from B(0,0) to AC (connecting (0,4) to (3,0))
        # Expected H: (1.92, 1.44)
        spec_h = add_altitude(spec, vertex="B", base_a="A", base_b="C", h_name="H")
        pt_h = next(p for p in spec_h.points if p.name == "H")
        self.assertTrue(pt_h.aux)
        self.assertAlmostEqual(float(pt_h.x), 1.92, places=2)
        self.assertAlmostEqual(float(pt_h.y), 1.44, places=2)

        seg_bh = next(s for s in spec_h.segments if s.a == "B" and s.b == "H")
        self.assertTrue(seg_bh.aux)

        # Typst render check
        svg = render(spec_h, "svg")
        self.assertIn(b"<svg", svg)

    def test_add_median(self):
        spec = triangle_scene()
        # Median from A(0,4) to midpoint of BC (B(0,0), C(3,0))
        # Midpoint M: (1.5, 0)
        spec_m = add_median(spec, vertex="A", base_a="B", base_b="C", m_name="M")
        pt_m = next(p for p in spec_m.points if p.name == "M")
        self.assertTrue(pt_m.aux)
        self.assertAlmostEqual(float(pt_m.x), 1.5, places=2)
        self.assertAlmostEqual(float(pt_m.y), 0.0, places=2)

        seg_am = next(s for s in spec_m.segments if s.a == "A" and s.b == "M")
        self.assertTrue(seg_am.aux)

        svg = render(spec_m, "svg")
        self.assertIn(b"<svg", svg)

    def test_add_incircle(self):
        spec = triangle_scene()
        # Incenter of (0,4), (0,0), (3,0) right triangle is (1, 1) with r=1
        spec_in = add_incircle(spec, a_name="A", b_name="B", c_name="C", i_name="I")
        pt_i = next(p for p in spec_in.points if p.name == "I")
        self.assertTrue(pt_i.aux)
        self.assertAlmostEqual(float(pt_i.x), 1.0, places=2)
        self.assertAlmostEqual(float(pt_i.y), 1.0, places=2)

        circle = next(c for c in spec_in.circles if c.center == "I")
        self.assertTrue(circle.aux)
        self.assertAlmostEqual(float(circle.radius), 1.0, places=2)

        svg = render(spec_in, "svg")
        self.assertIn(b"<svg", svg)

    def test_add_centroid(self):
        spec = triangle_scene()
        # Centroid G = (0+0+3)/3, (4+0+0)/3 = (1.0, 1.3333)
        spec_g = add_centroid(spec, a_name="A", b_name="B", c_name="C", g_name="G")
        pt_g = next(p for p in spec_g.points if p.name == "G")
        self.assertTrue(pt_g.aux)
        self.assertAlmostEqual(float(pt_g.x), 1.0, places=2)
        self.assertAlmostEqual(float(pt_g.y), 1.3333, places=2)

        medians = [s for s in spec_g.segments if s.b == "G" and s.aux]
        self.assertEqual(len(medians), 3)

        svg = render(spec_g, "svg")
        self.assertIn(b"<svg", svg)

    def test_add_external_tangents(self):
        # Circle at (0, 0) with radius 2, Point P at (4, 0)
        spec = SceneSpec(
            points=[
                ScenePoint(name="O", x="0", y="0"),
                ScenePoint(name="P", x="4", y="0"),
            ],
            circles=[SceneCircle(center="O", radius="2")],
        )
        spec_t = add_external_tangents(spec, p_name="P", circle_idx=0)
        t1 = next(p for p in spec_t.points if p.name == "T1")
        t2 = next(p for p in spec_t.points if p.name == "T2")
        self.assertTrue(t1.aux)
        self.assertTrue(t2.aux)
        # Expected T1: (1, sqrt(3)), T2: (1, -sqrt(3))
        self.assertAlmostEqual(float(t1.x), 1.0, places=2)
        self.assertAlmostEqual(abs(float(t1.y)), 1.732, places=2)
        self.assertAlmostEqual(float(t2.x), 1.0, places=2)
        self.assertAlmostEqual(abs(float(t2.y)), 1.732, places=2)

        # 2 tangents + 2 radii = 4 aux segments
        aux_segs = [s for s in spec_t.segments if s.aux]
        self.assertEqual(len(aux_segs), 4)

        svg = render(spec_t, "svg")
        self.assertIn(b"<svg", svg)
        png = render(spec_t, "png")
        self.assertTrue(png.startswith(b"\x89PNG"))


class SceneAuxTests(unittest.TestCase):
    """A scene the illustrate stage writes asks for an auxiliary construction; drawing applies it from the points."""

    def stage_output(self, **extra) -> dict:
        return {"draw": True, "caption": "수선을 그은 삼각형", "axes": False,
                "points": [{"name": "A", "x": "0", "y": "4"}, {"name": "B", "x": "0", "y": "0"},
                           {"name": "C", "x": "3", "y": "0"}],
                "segments": [{"from": "A", "to": "B", "length": "4"}, {"from": "B", "to": "C", "length": "3"},
                             {"from": "C", "to": "A", "length": "5"}],
                "polygons": [], "circles": [], "curves": [], "regions": [], "marks": [], "on_curves": [],
                **extra}

    def test_an_altitude_scene_renders_its_foot_labelled_h(self):
        spec = scene_from_stage(self.stage_output(
            aux=[{"recipe": "altitude", "args": ["B", "A", "C"], "name": ""}]))
        drawing = typst_scene(spec)
        self.assertIn('text(fill: rgb("#1F6F5C"), "H")', drawing)  # the foot, labelled like every aux point
        svg = render(spec, "svg")
        self.assertIn(b"<svg", svg)

    def test_every_recipe_the_contract_accepts_is_applied(self):
        for recipe, label in (("altitude", "H"), ("median", "M"), ("incircle", "I"), ("centroid", "G")):
            with self.subTest(recipe=recipe):
                spec = triangle_scene().model_copy(
                    update={"aux": [SceneAux(recipe=recipe, args=["A", "B", "C"])]})
                self.assertIn(f'text(fill: rgb("#1F6F5C"), "{label}")', typst_scene(spec))
        tangents = SceneSpec(points=[ScenePoint(name="O", x="0", y="0"), ScenePoint(name="P", x="4", y="0")],
                             circles=[SceneCircle(center="O", radius="2")],
                             aux=[SceneAux(recipe="external_tangents", args=["P", "O"])])
        drawing = typst_scene(tangents)
        for name in ("T1", "T2"):
            self.assertIn(f'text(fill: rgb("#1F6F5C"), "{name}")', drawing)

    def test_a_recipe_never_replaces_a_scene_point(self):
        from server.diagrams import DiagramError
        spec = triangle_scene().model_copy(
            update={"aux": [SceneAux(recipe="altitude", args=["A", "B", "C"], name="B")]})
        with self.assertRaises(DiagramError):
            typst_scene(spec)

    def test_an_auxiliary_point_that_replaces_a_scene_point_is_rejected(self):
        from pydantic import ValidationError
        payload = triangle_scene().model_dump()
        payload["aux"] = [{"recipe": "altitude", "args": ["A", "B", "C"], "name": "B"}]
        with self.assertRaises(ValidationError) as caught:
            SceneSpec.model_validate(payload)
        self.assertIn("the added point 'B' already exists", str(caught.exception))

    def test_a_default_auxiliary_name_that_the_scene_uses_is_rejected(self):
        from pydantic import ValidationError
        payload = triangle_scene().model_dump()
        payload["points"].append({"name": "H", "x": "1", "y": "1"})
        payload["aux"] = [{"recipe": "altitude", "args": ["A", "B", "C"], "name": ""}]
        with self.assertRaises(ValidationError) as caught:
            SceneSpec.model_validate(payload)
        self.assertIn("the added point 'H' already exists", str(caught.exception))

    def test_a_degenerate_auxiliary_input_is_rejected_by_the_model(self):
        from pydantic import ValidationError
        payload = SceneSpec(points=[ScenePoint(name="A", x="0", y="0"), ScenePoint(name="B", x="1", y="0"),
                                    ScenePoint(name="C", x="2", y="0")]).model_dump()
        payload["aux"] = [{"recipe": "incircle", "args": ["A", "B", "C"], "name": ""}]
        with self.assertRaises(ValidationError) as caught:
            SceneSpec.model_validate(payload)
        self.assertIn("are collinear", str(caught.exception))

    def test_a_recipe_the_geometry_cannot_apply_fails_the_drawing(self):
        from pydantic import ValidationError

        from server.diagrams import DiagramError
        points = [ScenePoint(name="O", x="0", y="0"), ScenePoint(name="P", x="1", y="0")]
        with self.assertRaises(ValidationError) as caught:
            SceneSpec(points=points, circles=[SceneCircle(center="O", radius="2")],
                      aux=[SceneAux(recipe="external_tangents", args=["P", "O"])])
        self.assertIn("no tangent", str(caught.exception))
        spec = SceneSpec(points=points, circles=[SceneCircle(center="O", radius="2")]).model_copy(
            update={"aux": [SceneAux(recipe="external_tangents", args=["P", "O"])]})
        with self.assertRaises(DiagramError):
            typst_scene(spec)


if __name__ == "__main__":
    unittest.main()
