"""Stage rules from the measured figure-theme run (todo 47/48): a stage adds only its step's construction and value,
names what it adds, and a short explanation does not get four frames."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from contracts import ContractError
from scene import check_scene, salvage_scene
from test_illustrate_stage import ScriptedProvider, generate
from test_illustrate_stage import scene as illustrate_scene
from test_scene import TRIG_GIVEN, TRIG_STEPS, point, scene, triangle_stages


def reasons(output, **kwargs) -> list[str]:
    with unittest.TestCase().assertRaises(ContractError) as caught:
        check_scene(output, **kwargs)
    return caught.exception.details


TRIANGLE = [point("A", "0", "0"), point("B", "4", "0"), point("C", "0", "3")]
SIDES = [{"from": "A", "to": "B", "aux": False, "length": "4", "stage": 0},
         {"from": "B", "to": "C", "aux": False, "length": "", "stage": 0},
         {"from": "C", "to": "A", "aux": False, "length": "3", "stage": 0}]


def shading_only_last_stage() -> dict:
    """T01/T07: the final stage only shades the triangle the earlier stages already drew."""
    return scene(
        caption="수선을 내린 직각삼각형",
        stages=[{"stepId": "", "caption": "주어진 삼각형"}, {"stepId": "s1", "caption": "수선을 내린다"},
                {"stepId": "s2", "caption": "넓이를 색칠한다"}],
        points=[*TRIANGLE, {**point("H", "1", "0"), "aux": True, "stage": 1}],
        segments=[*SIDES, {"from": "A", "to": "H", "aux": True, "length": "1", "stage": 1}],
        polygons=[{"vertices": ["A", "B", "C"], "shade": True, "stage": 2}])


def radius_value_missing() -> dict:
    """S02: the stage adds the inscribed circle but does not print the radius its step computes."""
    return scene(
        caption="원에 내접하는 삼각형과 내접원",
        stages=[{"stepId": "", "caption": "주어진 원"}, {"stepId": "s1", "caption": "내접원을 그린다"}],
        points=[point("O", "0", "0"), point("A", "2", "0"), {**point("E", "-1", "0"), "stage": 1}],
        segments=[{"from": "O", "to": "A", "aux": False, "length": "2", "stage": 0},
                  {"from": "O", "to": "E", "aux": True, "length": "", "stage": 1}],
        circles=[{"center": "O", "radius": "2", "aux": False, "stage": 0},
                 {"center": "O", "radius": "1", "aux": False, "stage": 1}])


def angle_value_missing() -> dict:
    """T03: the step computes the angle at C but the mark prints no value."""
    return scene(
        caption="직각이등변삼각형의 각",
        stages=[{"stepId": "", "caption": "주어진 삼각형"}, {"stepId": "s1", "caption": "각을 확인한다"}],
        points=[point("A", "0", "0"), point("B", "1", "0"), point("C", "0", "1"),
                {**point("D", "1/5", "1/5"), "aux": True, "stage": 1}],
        segments=[{"from": "A", "to": "B", "aux": False, "length": "1", "stage": 0},
                  {"from": "B", "to": "C", "aux": False, "length": "sqrt(2)", "stage": 0},
                  {"from": "C", "to": "A", "aux": False, "length": "1", "stage": 0}],
        marks=[{"kind": "angle", "vertex": "C", "from": "A", "to": "B", "value": "", "stage": 1}])


def unnamed_added_points() -> dict:
    """S02/S04/S06: D, E, F appear only in the figure; no step names them."""
    return scene(
        caption="닮은 정삼각형",
        stages=[{"stepId": "", "caption": "주어진 삼각형"}, {"stepId": "s1", "caption": "작은 삼각형을 그린다"},
                {"stepId": "s2", "caption": "닮은 삼각형"}],
        points=[point("A", "0", "0"), point("B", "3", "0"), point("C", "3/2", "3*sqrt(3)/2"),
                {**point("D", "1", "1"), "stage": 1}, {**point("E", "2", "1"), "stage": 1},
                {**point("F", "3/2", "2"), "stage": 1}],
        segments=[{"from": "A", "to": "B", "aux": False, "length": "3", "stage": 0},
                  {"from": "B", "to": "C", "aux": False, "length": "", "stage": 0},
                  {"from": "C", "to": "A", "aux": False, "length": "", "stage": 0}],
        polygons=[{"vertices": ["D", "E", "F"], "shade": True, "stage": 2}])


def radius_without_its_step() -> dict:
    """T12: stage 1 adds a radius although its step is only about a chord and a tangent."""
    return scene(
        caption="접선과 현이 이루는 각",
        stages=[{"stepId": "", "caption": "주어진 원"}, {"stepId": "s1", "caption": "접선과 현의 각"}],
        points=[point("O", "0", "0"), point("A", "1", "0"), point("B", "-1/2", "sqrt(3)/2")],
        segments=[{"from": "O", "to": "A", "aux": True, "length": "", "stage": 1},
                  {"from": "A", "to": "B", "aux": False, "length": "", "stage": 0}],
        circles=[{"center": "O", "radius": "1", "aux": False, "stage": 0}])


class StageTuningTests(unittest.TestCase):
    def test_a_shading_only_stage_is_merged_into_the_previous_one(self):
        scene_out = check_scene(shading_only_last_stage(), steps=["점 H에서 AB에 수선을 내린다.", "넓이를 구한다."],
                                given="삼각형 ABC", step_ids=["s1", "s2"], step_math=["1", ""])
        self.assertEqual(len(scene_out["stages"]), 2)
        self.assertTrue(any("merged stage 2 into stage 1" in note for note in scene_out["auto_fixed"]))
        self.assertEqual({poly.get("stage") for poly in scene_out["polygons"]}, {1})

    def test_a_short_explanation_gets_at_most_two_frames(self):
        from scene import _auto_fix
        fixed, notes = _auto_fix(triangle_stages(), 2)
        self.assertLessEqual(len(fixed["stages"]), 2)
        self.assertTrue(any("at most 2 frames" in note for note in notes))

    def test_the_radius_a_step_computes_is_printed_on_its_one_unlabelled_segment(self):
        # Before live run K the scene was sent back for it; the value and the segment are known, so it is printed here
        checked = check_scene(radius_value_missing(), steps=["반지름 OE의 길이를 구한다."],
                              given="반지름이 2인 원", step_ids=["s1"], step_math=["r=1"])
        self.assertTrue(any(note.startswith("printed 1 on segment") for note in checked["auto_fixed"]),
                        checked["auto_fixed"])

    def test_a_stage_must_mark_the_angle_its_step_computes(self):
        found = " | ".join(reasons(angle_value_missing(), steps=["각 C가 45도임을 확인하고 점 D를 잡는다."],
                                   given="직각이등변삼각형 ABC", step_ids=["s1"], step_math=["45"]))
        self.assertIn("computes 45", found)
        self.assertIn("does not print 45°", found)

    def test_a_stage_must_not_use_more_stages_than_its_steps(self):
        scene_out = check_scene(shading_only_last_stage(), steps=["점 H에서 AB에 수선을 내린다."],
                                given="삼각형 ABC", step_ids=["s1"], step_math=["1"])
        self.assertLessEqual(len(scene_out["stages"]) - 1, 1)
        self.assertTrue(any("merged stage 2 into stage 1" in note for note in scene_out["auto_fixed"]))

    def test_points_a_stage_adds_must_be_named_by_that_step(self):
        found = " | ".join(reasons(unnamed_added_points(), steps=["내접원의 반지름을 구한다.", "닮은 삼각형을 그린다."],
                                   given="정삼각형", step_ids=["s1", "s2"]))
        for name in ("D", "E", "F"):
            self.assertIn(f"point {name}: stage 1 adds it but its step never names it", found)
        self.assertIn("the step names no points", found)

    def test_a_radius_no_step_uses_is_rejected_in_its_own_stage(self):
        found = " | ".join(reasons(radius_without_its_step(),
                                   steps=["현 AB와 접선이 이루는 각을 구한다."], given="원 O", step_ids=["s1"]))
        self.assertIn("segment OA: an auxiliary line no step names or uses by length", found)

    def test_an_auxiliary_element_in_the_given_figure_is_moved_to_the_first_stage(self):
        from scene import _auto_fix
        given_stage = radius_without_its_step()
        given_stage["segments"][0]["stage"] = 0
        fixed, notes = _auto_fix(given_stage, 5)
        self.assertEqual(fixed["segments"][0]["stage"], 1)
        self.assertTrue(any("moved an auxiliary element from stage 0" in note for note in notes))

    def test_a_stage_length_label_is_still_checked_against_its_coordinates(self):
        wrong = radius_without_its_step()
        wrong["segments"][1] = {"from": "A", "to": "B", "aux": False, "length": "2", "stage": 0}
        found = " | ".join(reasons(wrong, steps=["현 AB와 접선이 이루는 각을 구한다."], given="원 O",
                                   step_ids=["s1"]))
        self.assertIn("printed length 2", found)

    def test_a_radius_that_stops_inside_the_circle_is_sent_back(self):
        short = scene(
            caption="원의 반지름",
            stages=[{"stepId": "", "caption": "주어진 원"}, {"stepId": "s1", "caption": "반지름"}],
            points=[point("O", "0", "0"), point("B", "2", "0"), {**point("X", "1/2", "0"), "stage": 1}],
            segments=[{"from": "B", "to": "X", "aux": True, "length": "2", "stage": 1}],
            circles=[{"center": "O", "radius": "2", "aux": False, "stage": 0}])
        found = " | ".join(reasons(short, steps=["반지름 BX를 긋는다."], given="원 O", step_ids=["s1"],
                                   step_math=["2"]))
        self.assertIn("stops inside the circle", found)

    def test_a_value_message_quotes_the_form_the_step_wrote(self):
        output = scene(
            caption="원의 반지름",
            stages=[{"stepId": "", "caption": "주어진 원"}, {"stepId": "s1", "caption": "반지름"}],
            points=[point("A", "0", "0"), {**point("B", "4", "2*sqrt(3)"), "stage": 1},
                    {**point("C", "-4", "2*sqrt(3)"), "stage": 1}],
            # two segments as long as the value: which one the step means is the model's to say
            segments=[{"from": "A", "to": "B", "aux": True, "length": "", "stage": 1},
                      {"from": "A", "to": "C", "aux": True, "length": "", "stage": 1}])
        found = " | ".join(reasons(output, steps=["반지름 AB, AC를 구한다."], given="원", step_ids=["s1"],
                                   step_math=["r=2*sqrt(7)"]))
        self.assertIn("2√7", found)

    def test_a_caption_is_dropped_instead_of_spending_an_attempt(self):
        bad = triangle_stages()
        bad["caption"] = "AB=8인 삼각형"
        bad["stages"][1]["caption"] = "2단계"
        cleaned = check_scene(bad, steps=TRIG_STEPS, given=TRIG_GIVEN, step_ids=["s1", "s2"])
        self.assertEqual(cleaned["caption"], "")
        self.assertEqual(cleaned["stages"][1]["caption"], "")
        self.assertTrue(any("invalid caption" in note for note in cleaned["auto_fixed"]))

    def test_a_radius_written_as_a_point_name_is_read_as_its_distance(self):
        output = scene(
            caption="원과 현",
            points=[point("O", "0", "0"), point("A", "3", "0"), point("B", "0", "4")],
            circles=[{"center": "O", "radius": "A", "aux": False}],
            segments=[{"from": "O", "to": "A", "aux": False, "length": "3"}])
        cleaned = check_scene(output)
        self.assertEqual(cleaned["circles"][0]["radius"], "3")
        self.assertTrue(any("radius 'A'" in note for note in cleaned["auto_fixed"]))

    def test_salvage_keeps_the_valid_part_of_a_scene(self):
        broken = scene(
            caption="닮은 삼각형",
            stages=[{"stepId": "", "caption": "주어진 삼각형"}, {"stepId": "s1", "caption": "새 점"}],
            points=[point("A", "0", "0"), point("B", "4", "0"), point("C", "0", "3"),
                    {**point("P", "1", "1"), "stage": 1}],
            segments=[{"from": "A", "to": "B", "aux": False, "length": "4", "stage": 0},
                      {"from": "B", "to": "C", "aux": False, "length": "", "stage": 0},
                      {"from": "C", "to": "A", "aux": False, "length": "3", "stage": 0}])
        kept = salvage_scene(broken, steps=["새 점을 잡는다."], given="삼각형 ABC", step_ids=["s1"])
        self.assertIsNotNone(kept)
        self.assertLessEqual(len(kept["stages"]), 1)
        self.assertTrue(any("kept the largest valid part" in note for note in kept["auto_fixed"]))

    def test_salvage_keeps_the_given_figure_when_an_element_names_a_stage_that_does_not_exist(self):
        # The model numbered a stage it never declared. Folding stages cannot reach it, so the given-figure fallback
        # must reset every element to stage 0; it used to keep the old numbers and lose the whole drawing.
        broken = scene(
            caption="삼각형",
            stages=[{"stepId": "", "caption": "주어진 삼각형"}],
            points=[point("A", "0", "0"), point("B", "4", "0"), {**point("C", "0", "3"), "stage": 2}],
            segments=[{"from": "A", "to": "B", "aux": False, "length": "4", "stage": 0},
                      {"from": "B", "to": "C", "aux": False, "length": "", "stage": 0},
                      {"from": "C", "to": "A", "aux": False, "length": "3", "stage": 0}])
        kept = salvage_scene(broken, given="삼각형 ABC")
        self.assertIsNotNone(kept)
        self.assertEqual(kept["stages"], [])
        self.assertEqual({p["name"] for p in kept["points"]}, {"A", "B", "C"})
        self.assertTrue(any("kept only the given figure" in note for note in kept["auto_fixed"]))

    def test_salvage_returns_nothing_when_even_the_given_figure_is_invalid(self):
        broken = scene(points=[point("A", "0", "0"), point("B", "2", "0")],
                       segments=[{"from": "A", "to": "B", "aux": False, "length": "3"}])
        self.assertIsNone(salvage_scene(broken))

    def test_the_given_figure_is_never_trimmed_by_linkage(self):
        from scene import _drop_untied
        given = scene(points=[point("A", "0", "0"), point("B", "4", "0"), point("C", "0", "3")],
                      segments=[{"from": "A", "to": "B", "aux": False, "length": "4", "stage": 0},
                                {"from": "B", "to": "C", "aux": False, "length": "", "stage": 0},
                                {"from": "C", "to": "A", "aux": False, "length": "3", "stage": 0}])
        kept, notes = _drop_untied(given, [], ["문제의 삼각형"], "삼각형 ABC", only_stage=0)
        self.assertEqual(notes, [])
        self.assertEqual({p["name"] for p in kept["points"]}, {"A", "B", "C"})

    def test_only_the_caption_that_breaks_the_rule_is_cleared(self):
        output = triangle_stages()
        output["stages"][1]["caption"] = "2단계"
        cleaned = check_scene(output, steps=TRIG_STEPS, given=TRIG_GIVEN, step_ids=["s1", "s2"])
        self.assertEqual(cleaned["stages"][1]["caption"], "")
        self.assertEqual(cleaned["stages"][2]["caption"], "수선의 발을 잡는다")

    def test_a_formula_outside_the_grammar_is_rejected_before_release(self):
        from open_stages import text_problems
        problems, jobs, _owners = text_problems("3단계", "$x \\oplus y$를 만족한다.", "x 2", "문제")
        self.assertTrue(any("outside the formula grammar" in problem for problem in problems))
        self.assertEqual(jobs, [])
        from server.presentation import check_message
        message = check_message("fail", "Unknown name '>'")
        self.assertIn("문법에 없는 기호", message)
        self.assertNotEqual(message, "자동 확인에서 문제를 찾았어요. 해당 풀이를 고쳐 주세요.")

    def test_a_chord_added_at_a_later_stage_is_checked_against_its_coordinates(self):
        wrong = triangle_stages()
        wrong["segments"][2] = {"from": "B", "to": "C", "aux": False, "length": "8", "stage": 1}
        found = " | ".join(reasons(wrong, steps=TRIG_STEPS, given=TRIG_GIVEN, step_ids=["s1", "s2"]))
        self.assertIn("printed length 8", found)

    def test_provenance_records_the_auto_fix(self):
        bad = illustrate_scene("5")
        bad["caption"] = "AB=13인 삼각형"
        with tempfile.TemporaryDirectory() as tmp:
            result = generate(ScriptedProvider(bad), Path(tmp))
        self.assertTrue(result.provenance.get("illustration_fixed"))
        self.assertTrue(any("invalid caption" in note for note in result.provenance["illustration_fixed"]))

    def test_a_confirmed_figure_fact_that_contradicts_the_scene_is_named(self):
        """T09: the fallback came from the confirmed fact AB=6 (the scan read the chord as 6, not 6√3)."""
        found = " | ".join(reasons(triangle_stages(), facts=["$\\overline{AB}=6$"], steps=["BC를 구한다."],
                                   given="삼각형 ABC", step_ids=["s1"]))
        self.assertIn("confirmed condition AB=6", found)


if __name__ == "__main__":
    unittest.main()
