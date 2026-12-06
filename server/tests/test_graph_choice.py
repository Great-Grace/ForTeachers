"""F3 graph choices on the server: transcription stores the read shapes unconfirmed, generation sends them only
after the teacher confirms, and the chosen mark becomes the answer."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from server.config import Config
from server.harness import GenerationInput, LiveHarness
from server.models import GraphChoice, GraphChoiceShape, Problem, User
from server.testing import RunningServer, draft, terminal
from server.tests.test_figure_facts import RecordingGenerator, _make_png
from server.worksheets import reconcile_solution

SQUARE = {"start": "zero", "end_vs_start": "higher", "monotonic": "increasing", "concavity": ["up"]}
ROOT = {**SQUARE, "concavity": ["down"]}
GRAPH = {"var": "x", "from": "0", "to": "1", "choices": [{"label": "①", **ROOT}, {"label": "②", **SQUARE}]}


def graph_problem(confirmed: bool) -> Problem:
    shapes = [GraphChoiceShape(label=c["label"], start=c["start"], endVsStart=c["end_vs_start"],
                               monotonic=c["monotonic"], concavity=c["concavity"]) for c in GRAPH["choices"]]
    return Problem(id="p1", number="1", text="그래프의 개형으로 알맞은 것은?\n① 그림1  ② 그림2", needsFigure=True,
                   figureFactsConfirmed=confirmed, confirmed=True,
                   graphChoice=GraphChoice(variable="x", rangeStart="0", rangeEnd="1", choices=shapes))


class GraphChoiceTranscriptionTests(unittest.TestCase):
    def setUp(self):
        patcher = patch("server.figures.detect_figures", side_effect=lambda pages, **kwargs: [[] for _ in pages])
        patcher.start()
        self.addCleanup(patcher.stop)

    def transcribe(self, graph) -> dict:
        canned = [{"number": "1", "text": "그래프의 개형으로 알맞은 것은?", "choices": ["$1$", "$2$"], "needs_figure": True,
                   "figure_note": "그래프 선지", "figure_facts": [], "graph_choice": graph}]
        running = RunningServer(RecordingGenerator(canned=canned))
        self.addCleanup(running.close)
        browser = running.browser
        ws = browser.worksheet()
        ws = browser.request("POST", f"/api/worksheets/{ws['id']}/source", raw=_make_png(200, 200),
                             headers={"Content-Type": "image/png", "X-File-Name": "page.png"}).data
        job = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"]}).data
        response = browser.events(job["jobId"])
        try:
            self.assertEqual(terminal(response)[-1]["state"], "completed")
        finally:
            response.close()
        return browser.request("GET", f"/api/worksheets/{ws['id']}").data["problems"][0]

    def test_read_shapes_are_stored_for_the_teacher_to_confirm(self):
        problem = self.transcribe(GRAPH)
        self.assertEqual(problem["graphChoice"]["choices"][1],
                         {"label": "②", "start": "zero", "endVsStart": "higher", "monotonic": "increasing",
                          "concavity": ["up"]})
        self.assertFalse(problem["figureFactsConfirmed"])

    def test_a_malformed_reading_is_dropped(self):
        self.assertIsNone(self.transcribe({**GRAPH, "choices": [{"label": "①"}]})["graphChoice"])


class GraphChoiceGenerationTests(unittest.TestCase):
    def generate(self, problem: Problem, provenance: dict, extracted: dict | None = None, answer: str = "x^2"):
        with tempfile.TemporaryDirectory() as tmp:
            harness = LiveHarness(Config(data_path=Path(tmp)), provider=MagicMock(is_dev=False))
            self.addCleanup(harness.close)
            sent = {}

            def fake_generate(request):
                sent["direction"] = request.direction
                return SimpleNamespace(
                    state="draft_ready", checks=[], document={}, narration=[], extracted=extracted or {},
                    selected_path={"id": "a", "name": "풀이", "final_answer": answer, "steps": []},
                    provenance={"verification_level": "cross_checked", "provider_results": [], "open_mode": True,
                                **provenance})
            harness.pipeline.generate = MagicMock(side_effect=fake_generate)
            solution = harness.generate(User(id="t", email="t@example.com"),
                                        GenerationInput(problem=problem, key="job:p1", frame="standard"))
            return solution, sent["direction"]

    def test_confirmed_shapes_are_sent_and_the_chosen_mark_is_the_answer(self):
        chosen = {"index": 1, "label": "②", "function": "x^2", "shape": SQUARE}
        solution, direction = self.generate(graph_problem(confirmed=True), {"graph_choice": chosen})
        self.assertEqual(direction["graph_choice"], GRAPH)
        self.assertEqual(solution.finalAnswer, "② ($x^{2}$의 그래프)")
        self.assertIsNone(solution.reference.answer)
        self.assertTrue(any(c.status == "pass" and "② 선지" in c.message for c in solution.checks))
        # The solved function is drawn over the confirmed range, from the formula alone
        figure = next(b for b in solution.document if b.kind == "figure")
        self.assertEqual((figure.diagram.functions[0].expr, figure.diagram.functions[0].start,
                          figure.diagram.functions[0].end), ("x^2", "0", "1"))

    def test_a_vertex_problem_gets_the_graph_of_its_function(self):
        problem = Problem(id="p1", number="1", text="꼭짓점을 구하시오.", confirmed=True)
        extracted = {"goal": "꼭짓점의 좌표를 구한다", "facts": [{"key": "function", "value": "y=x^2-4*x+3"}]}
        solution, _ = self.generate(problem, {}, extracted, answer="(2, -1)")
        figure = next(b for b in solution.document if b.kind == "figure")
        self.assertEqual((figure.diagram.functions[0].expr, figure.diagram.points[0].label), ("x^2-4*x+3", "(2, -1)"))

    def test_unconfirmed_shapes_are_sent_and_the_draft_waits_for_their_confirmation(self):
        # The shapes are used before the teacher confirms them (the draft is marked and cannot be approved until
        # they are, FIGURE_PROBLEMS_SPEC §7); a problem that does not need its figure sends none.
        _, direction = self.generate(graph_problem(confirmed=False), {})
        self.assertEqual(direction["graph_choice"], GRAPH)
        self.assertTrue(graph_problem(confirmed=False).figure_facts_unconfirmed())
        _, direction = self.generate(graph_problem(confirmed=False).model_copy(update={"needsFigure": False}), {})
        self.assertNotIn("graph_choice", direction)

    def test_editing_the_shapes_invalidates_the_explanation(self):
        before = graph_problem(confirmed=True).model_copy(update={"solution": draft()})
        changed = before.graphChoice.model_copy(update={"rangeEnd": "2"})
        self.assertIsNone(reconcile_solution(before.model_copy(update={"graphChoice": changed}), before).solution)
        self.assertIsNotNone(reconcile_solution(before, before).solution)


if __name__ == "__main__":
    unittest.main()
