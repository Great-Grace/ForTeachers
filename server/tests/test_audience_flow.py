"""Tests for target audience flow, step folding, and export numbering."""

import unittest
from types import SimpleNamespace

from server.doc_blocks import assemble_document
from server.export_document import Para, worksheet_items
from server.harness import GenerationInput, LiveHarness
from server.models import APIError, Problem, Solution, Step, User
from server.pdf_export import typst_source
from server.testing import ControlledGenerator, RunningServer
from server.tests.test_docx_export import golden_worksheet


class AudienceFlowTests(unittest.TestCase):
    def test_patch_audience_persists_and_get_returns_it(self):
        # Given: a running test server and registered teacher
        running = RunningServer()
        self.addCleanup(running.close)
        browser = running.browser
        worksheet = browser.worksheet()
        self.assertEqual(worksheet.get("audience"), "auto")

        # When: PATCH is sent with a valid audience "m3s1"
        patch_res = browser.request(
            "PATCH",
            f"/api/worksheets/{worksheet['id']}",
            {"revision": worksheet["revision"], "audience": "m3s1"},
        )

        # Then: PATCH persists audience "m3s1" and GET returns it
        self.assertEqual(patch_res.status, 200, patch_res.data)
        self.assertEqual(patch_res.data["audience"], "m3s1")
        get_res = browser.request("GET", f"/api/worksheets/{worksheet['id']}")
        self.assertEqual(get_res.status, 200, get_res.data)
        self.assertEqual(get_res.data["audience"], "m3s1")

    def test_patch_invalid_audience_returns_422(self):
        # Given: a worksheet on the test server
        running = RunningServer()
        self.addCleanup(running.close)
        browser = running.browser
        worksheet = browser.worksheet()

        # When: PATCH is sent with an invalid audience value
        patch_res = browser.request(
            "PATCH",
            f"/api/worksheets/{worksheet['id']}",
            {"revision": worksheet["revision"], "audience": "invalid_audience"},
        )

        # Then: server rejects with 422 Unprocessable Entity
        self.assertEqual(patch_res.status, 422)

    def test_generation_needs_a_chosen_audience(self):
        # ADR-006 amendment (2026-10-20): no "auto"; the teacher chooses whom the explanation is for
        running = RunningServer(ControlledGenerator())
        self.addCleanup(running.close)
        browser = running.browser
        worksheet = browser.source(browser.worksheet(), b"x-2=0")
        problem = {**worksheet["problems"][0], "confirmed": True}
        saved = browser.request("PATCH", f"/api/worksheets/{worksheet['id']}",
                                {"revision": worksheet["revision"], "problems": [problem]}).data
        self.assertEqual(saved["audience"], "auto")
        refused = browser.request("POST", f"/api/worksheets/{worksheet['id']}/generate",
                                  {"revision": saved["revision"], "problemIds": [problem["id"]]})
        self.assertEqual((refused.status, refused.data["error"]["code"]), (422, "audience_required"), refused.data)
        chosen = browser.request("PATCH", f"/api/worksheets/{worksheet['id']}",
                                 {"revision": saved["revision"], "audience": "m1s1"}).data
        started = browser.request("POST", f"/api/worksheets/{worksheet['id']}/generate",
                                  {"revision": chosen["revision"], "problemIds": [problem["id"]]})
        self.assertEqual(started.status, 202, started.data)

    def test_a_problem_depth_reaches_the_engine_and_changing_it_needs_a_new_explanation(self):
        from server.worksheets import reconcile_solution
        problem = Problem(id="p", number="1", text="x+1=3", confirmed=True, depth="deep",
                          solution=Solution(title="t", summary="", steps=[], finalAnswer="x=2", checks=[], status="draft"))
        direction = LiveHarness._direction(GenerationInput(problem=problem, key="k", frame="standard", audience="m1s1"))
        self.assertEqual(direction["depth"], "deep")
        auto = problem.model_copy(update={"depth": "auto"})
        self.assertNotIn("depth", LiveHarness._direction(GenerationInput(problem=auto, key="k", frame="standard")))
        self.assertIsNone(reconcile_solution(auto, problem).solution)
        self.assertIsNotNone(reconcile_solution(problem, problem).solution)

    def test_fold_step_exports_without_step_para_and_numbers_next_step_as_1(self):
        # Given: a golden worksheet whose solution has a fold step (heading "", body "", latex "x=2")
        # followed by a titled step
        worksheet = golden_worksheet("standard", 1)
        p0 = worksheet.problems[0]
        self.assertIsNotNone(p0.solution)
        fold_step = Step(id="step-fold", heading="", body="", latex="x=2")
        titled_step = Step(id="step-titled", heading="방정식 풀기", body="양변을 2로 나눈다.", latex="x=1")
        updated_solution = p0.solution.model_copy(
            update={
                "steps": [fold_step, titled_step],
                "document": [],
            }
        )
        test_ws = worksheet.model_copy(
            update={"problems": [p0.model_copy(update={"solution": updated_solution})]}
        )

        # When: worksheet items are produced and converted to Typst markup
        items = worksheet_items(test_ws, "teacher")
        source = typst_source(items)

        # Then: the fold step emits no "step" para but emits a "display" para, and titled step is numbered 1
        paras = [it for it in items if isinstance(it, Para)]
        step_paras = [p for p in paras if p.style == "step"]
        display_paras = [p for p in paras if p.style == "display"]

        self.assertEqual(len(step_paras), 1)
        self.assertEqual("".join(r.text for r in step_paras[0].runs), "방정식 풀기")

        fold_displays = [p for p in display_paras if any(r.text == "x=2" for r in p.runs)]
        self.assertTrue(fold_displays)

        self.assertIn('#step-title("1")', source)
        self.assertNotIn('#step-title("2")', source)

    def test_assemble_document_preserves_fold_step(self):
        # Given: a solution with a fold step having empty heading and body
        fold_step = Step(id="s-fold", heading="", body="", latex="x=2")
        solution = Solution(
            title="풀이",
            summary="요약",
            steps=[fold_step],
            finalAnswer="2",
            checks=[],
            status="draft",
        )

        # When: assemble_document is called
        blocks = assemble_document("standard", solution, {})

        # Then: step block is preserved with empty heading, empty body, and intact latex
        step_blocks = [b for b in blocks if b.kind == "step"]
        self.assertEqual(len(step_blocks), 1)
        self.assertEqual(step_blocks[0].heading, "")
        self.assertEqual(step_blocks[0].body, "")
        self.assertEqual(step_blocks[0].latex, "x=2")

    def test_live_harness_direction_includes_audience_when_set(self):
        # Given: LiveHarness wired to a mock pipeline capturing GenerationRequest
        class DummyPipeline:
            def __init__(self):
                self.captured = None

            def generate(self, req):
                self.captured = req
                return SimpleNamespace(
                    state="draft_ready",
                    selected_path={
                        "id": "p1",
                        "name": "Path 1",
                        "steps": [
                            {"id": "s1", "claim": "Fold claim", "math": "x=2"},
                            {"id": "s2", "claim": "Step 2", "math": "x=3"},
                        ],
                        "final_answer": "3",
                    },
                    checks=[],
                    provenance={
                        "verification_level": "verified",
                        "open_mode": True,
                        "audience": "m3s1",
                        "step_density": {"s1": "fold"},
                    },
                    document={},
                    narration=[
                        {"source_step_id": "s1", "explanation": "Fold expl"},
                        {"source_step_id": "s2", "heading": "2단계", "explanation": "Step 2 expl"},
                    ],
                    extracted={},
                )

        harness = object.__new__(LiveHarness)
        pipeline = DummyPipeline()
        harness.pipeline = pipeline

        user = User(id="teacher-1", email="teacher@example.com")
        problem = Problem(id="prob-1", number="1", text="x-2=0", confirmed=True)

        # When: generate is invoked with audience="m3s1"
        gen_input_m3s1 = GenerationInput(
            problem=problem,
            key="key-1",
            frame="standard",
            audience="m3s1",
        )
        solution = harness.generate(user, gen_input_m3s1)

        # Then: direction includes "audience": "m3s1"
        self.assertEqual(pipeline.captured.direction.get("audience"), "m3s1")
        # And fold step has empty heading/body
        self.assertEqual(solution.steps[0].heading, "")
        self.assertEqual(solution.steps[0].body, "")
        self.assertEqual(solution.steps[0].latex, "x = 2")
        self.assertEqual(solution.steps[1].heading, "2단계")
        self.assertEqual(solution.steps[1].body, "Step 2 expl")
        # And Solution records audience
        self.assertEqual(solution.audience, "m3s1")

    def test_live_harness_maps_above_audience_to_422(self):
        # Given: a pipeline result stopped with failure_code above_audience
        class DummyPipeline:
            def generate(self, req):
                return SimpleNamespace(
                    state="unsupported", selected_path=None, checks=[], document={}, narration=[], extracted={},
                    failure_code="above_audience",
                    provenance={"audience": "m3s1", "extracted_audience": "calculus1"},
                )

        harness = object.__new__(LiveHarness)
        harness.pipeline = DummyPipeline()
        user = User(id="teacher-1", email="teacher@example.com")
        problem = Problem(id="prob-1", number="1", text="f'(x)=0", confirmed=True)
        # When / Then
        with self.assertRaises(APIError) as caught:
            harness.generate(user, GenerationInput(problem=problem, key="k", frame="standard", audience="m3s1"))
        self.assertEqual(caught.exception.status, 422)
        self.assertEqual(caught.exception.code, "above_audience")
        self.assertIn("아직 배우지 않은 방법", caught.exception.message)
        self.assertIn("중3-1", caught.exception.message)

    def test_live_harness_direction_omits_audience_when_auto(self):
        # Given: LiveHarness wired to a mock pipeline
        class DummyPipeline:
            def __init__(self):
                self.captured = None

            def generate(self, req):
                self.captured = req
                return SimpleNamespace(
                    state="draft_ready",
                    selected_path={
                        "id": "p1",
                        "name": "Path 1",
                        "steps": [{"id": "s1", "claim": "Claim", "math": "x=2"}],
                        "final_answer": "2",
                    },
                    checks=[],
                    provenance={"verification_level": "verified", "open_mode": True},
                    document={},
                    narration=[{"source_step_id": "s1", "explanation": "Expl"}],
                    extracted={},
                )

        harness = object.__new__(LiveHarness)
        pipeline = DummyPipeline()
        harness.pipeline = pipeline

        user = User(id="teacher-1", email="teacher@example.com")
        problem = Problem(id="prob-1", number="1", text="x-2=0", confirmed=True)

        # When: generate is invoked with default audience="auto"
        gen_input_auto = GenerationInput(
            problem=problem,
            key="key-2",
            frame="standard",
            audience="auto",
        )
        solution = harness.generate(user, gen_input_auto)

        # Then: direction does not have "audience" key and solution.audience is None
        self.assertNotIn("audience", pipeline.captured.direction)
        self.assertIsNone(solution.audience)

    def test_jobs_passes_worksheet_audience_to_generation_input(self):
        # Given: ControlledGenerator and RunningServer with a worksheet having audience="m3s1"
        generator = ControlledGenerator()
        running = RunningServer(generator)
        self.addCleanup(running.close)
        self.addCleanup(generator.release.set)
        browser = running.browser

        ws = browser.source(browser.worksheet(), b"1. x=2")
        ws["problems"][0]["confirmed"] = True
        patched = browser.request(
            "PATCH",
            f"/api/worksheets/{ws['id']}",
            {"revision": ws["revision"], "audience": "m3s1", "problems": ws["problems"]},
        ).data

        # When: generation job is started
        res = browser.request(
            "POST",
            f"/api/worksheets/{patched['id']}/generate",
            {"revision": patched["revision"], "problemIds": [patched["problems"][0]["id"]]},
        )
        self.assertEqual(res.status, 202, res.data)
        self.assertTrue(generator.started.wait(5))
        generator.release.set()

        # Then: ControlledGenerator received GenerationInput with audience="m3s1"
        self.assertTrue(generator.requests)
        self.assertEqual(generator.requests[0].audience, "m3s1")


if __name__ == "__main__":
    unittest.main()
