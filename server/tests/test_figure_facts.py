"""Tests for figure facts transcription, confirmation gate, and generation with figure image."""

from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PIL import Image
from pydantic import ValidationError

from server.config import Config
from server.figures import FigureBox, crop_png
from server.harness import GenerationInput, LiveHarness, compose_figure_png, pipeline_text
from server.models import APIError, Problem, Solution, User
from server.testing import RunningServer, draft, terminal
from server.worksheets import reconcile_solution


def _make_png(w: int = 200, h: int = 200, color: tuple[int, int, int] = (200, 200, 200)) -> bytes:
    img = Image.new("RGB", (w, h), color=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class RecordingGenerator:
    def __init__(self, canned: list[dict] | None = None):
        self.canned = canned
        self.requests: list[GenerationInput] = []

    def transcribe(
        self, user: User, image_png: bytes, key: str, figure_labels: list[str] | None = None
    ) -> list[dict]:
        return self.canned if self.canned is not None else []

    def generate(self, user: User, request: GenerationInput) -> Solution:
        self.requests.append(request)
        return draft()


class FigureFactsModelTests(unittest.TestCase):
    def test_problem_defaults_and_validation(self):
        p = Problem(id="p1", number="1", text="문제 1")
        self.assertEqual(p.figureFacts, [])
        self.assertFalse(p.figureFactsConfirmed)

        p2 = Problem(
            id="p2",
            number="2",
            text="문제 2",
            figureFacts=["$AB=13$", "$\\angle C=90^\\circ$"],
            figureFactsConfirmed=True,
        )
        self.assertEqual(len(p2.figureFacts), 2)
        self.assertTrue(p2.figureFactsConfirmed)

        # String length exceeding 300 should fail
        with self.assertRaises(ValidationError):
            Problem(id="p3", number="3", text="문제 3", figureFacts=["x" * 301])

        # More than 20 facts should fail
        with self.assertRaises(ValidationError):
            Problem(id="p4", number="4", text="문제 4", figureFacts=["fact"] * 21)

    def test_reconcile_solution_invalidates_on_facts_or_confirmation_change(self):
        dummy_solution = draft()
        base = Problem(
            id="p1",
            number="1",
            text="문제 1",
            confirmed=True,
            needsFigure=True,
            figureFacts=["$AB=13$"],
            figureFactsConfirmed=True,
            solution=dummy_solution,
        )

        # Unchanged preserves solution
        same = base.model_copy()
        self.assertIsNotNone(reconcile_solution(same, base).solution)

        # Changing figureFacts invalidates solution
        edited_facts = base.model_copy(update={"figureFacts": ["$AB=15$"]})
        self.assertIsNone(reconcile_solution(edited_facts, base).solution)

        # Taking the confirmation back keeps the draft but marks it as made from unconfirmed facts; confirming
        # again (facts unchanged) clears the mark. The mark is the server's: a client claim is overwritten.
        unconfirmed = reconcile_solution(base.model_copy(update={"figureFactsConfirmed": False}), base)
        self.assertIsNotNone(unconfirmed.solution)
        self.assertTrue(unconfirmed.solution.unconfirmedFigureFacts)
        reconfirmed = reconcile_solution(unconfirmed.model_copy(update={"figureFactsConfirmed": True}), unconfirmed)
        self.assertFalse(reconfirmed.solution.unconfirmedFigureFacts)
        claimed = unconfirmed.model_copy(update={"solution": unconfirmed.solution.model_copy(update={"unconfirmedFigureFacts": False})})
        self.assertTrue(reconcile_solution(claimed, unconfirmed).solution.unconfirmedFigureFacts)

    def test_an_unconfirmed_facts_draft_cannot_be_approved_or_exported(self):
        from server.export_document import exportable
        from server.models import APIError, Worksheet
        made = draft().model_copy(update={"unconfirmedFigureFacts": True})
        problem = Problem(id="p1", number="1", text="문제 1", confirmed=True, needsFigure=True,
                          figureFacts=["$AB=13$"], figureFactsConfirmed=False, solution=made)
        approving = problem.model_copy(update={"solution": made.model_copy(update={"status": "approved"})})
        with self.assertRaises(APIError) as refused:
            reconcile_solution(approving, problem)
        self.assertEqual(refused.exception.code, "figure_unconfirmed")
        self.assertIn("그림", refused.exception.message)
        # Confirming the facts in the same save lets the approval through
        approved = reconcile_solution(approving.model_copy(update={"figureFactsConfirmed": True}), problem)
        self.assertEqual(approved.solution.status, "approved")
        self.assertFalse(approved.solution.unconfirmedFigureFacts)
        # The screen clears the mark locally when the facts are confirmed (changeProblem); the server owns the field,
        # so that is not an edit of the explanation and the approval still goes through (UC-E09)
        cleared = approving.model_copy(update={"figureFactsConfirmed": True, "solution": made.model_copy(
            update={"status": "approved", "unconfirmedFigureFacts": False})})
        kept = reconcile_solution(cleared, problem).solution
        assert kept is not None
        self.assertEqual(kept.status, "approved")
        # The export gate refuses a marked draft even if it were approved
        sheet = Worksheet(id="w", title="t", revision=1, updatedAt="2026-11-08T00:00:00Z", problems=[
            problem.model_copy(update={"solution": made.model_copy(update={"status": "approved"})})])
        with self.assertRaises(APIError) as blocked:
            exportable(sheet)
        self.assertEqual(blocked.exception.code, "not_exportable")

    MADE = draft().model_copy(update={"unconfirmedFigureFacts": True})

    def _figure_draft(self, status: str = "draft", **update) -> Problem:
        """A confirmed problem whose draft was made from figure facts the teacher has not confirmed."""
        return Problem(id="p1", number="1", text="문제 1", confirmed=True, needsFigure=True, figureFacts=["$AB=3$"],
                       figureFactsConfirmed=False, solution=self.MADE.model_copy(update={"status": status}),
                       ).model_copy(update=update)

    def test_turning_the_figure_off_drops_a_draft_made_from_its_facts(self):
        # Review S1: '그림 없이 풀 수 있어요' kept the draft (its text carries the facts) and cleared the mark, so it
        # could be approved and exported though the facts were never confirmed. The draft must be remade without it.
        base = self._figure_draft()
        approving = self._figure_draft("approved", needsFigure=False)
        self.assertIsNone(reconcile_solution(approving, base).solution)
        # Turning it back on changes what the explanation is made from too
        plain = base.model_copy(update={"needsFigure": False, "solution": draft()})
        self.assertIsNone(reconcile_solution(plain.model_copy(update={"needsFigure": True}), plain).solution)

    def test_unticking_the_confirmation_on_an_approved_problem_sends_it_back_to_draft(self):
        # Review S3: the save failed with 422 figure_unconfirmed. The approval goes back to draft with the mark set.
        approved = self._figure_draft("approved", figureFactsConfirmed=True)
        unticked = reconcile_solution(approved.model_copy(update={"figureFactsConfirmed": False}), approved)
        assert unticked.solution is not None
        self.assertEqual(unticked.solution.status, "draft")
        self.assertTrue(unticked.solution.unconfirmedFigureFacts)
        # Approving again before the facts are confirmed is still refused
        with self.assertRaises(APIError) as refused:
            reconcile_solution(self._figure_draft("approved"), unticked)
        self.assertEqual(refused.exception.code, "figure_unconfirmed")

    def test_the_server_printable_looks_at_the_problem_figure_state(self):
        # Review S3: an approved explanation without the mark (saved before the mark existed) on a problem whose figure
        # facts are unconfirmed printed on the server while the screen kept it out (src/saas.ts printable).
        from server.export_document import exportable, printable
        from server.models import Worksheet
        old = self._figure_draft(solution=draft().model_copy(update={"status": "approved"}))
        self.assertFalse(printable(old))
        with self.assertRaises(APIError):
            exportable(Worksheet(id="w", title="t", revision=1, updatedAt="2026-11-08T00:00:00Z", problems=[old]))
        self.assertTrue(printable(old.model_copy(update={"figureFactsConfirmed": True})))


class ComposeFigurePngTests(unittest.TestCase):
    def test_compose_empty(self):
        self.assertIsNone(compose_figure_png([]))

    def test_compose_single(self):
        c1 = _make_png(60, 80)
        res = compose_figure_png([c1])
        self.assertIsNotNone(res)
        with Image.open(io.BytesIO(res)) as img:
            self.assertEqual(img.size, (60, 80))

    def test_compose_multiple_stacks_vertically_with_8px_white_gap(self):
        c1 = _make_png(60, 80, color=(100, 100, 100))
        c2 = _make_png(100, 50, color=(150, 150, 150))
        res = compose_figure_png([c1, c2])
        self.assertIsNotNone(res)
        with Image.open(io.BytesIO(res)) as img:
            expected_width = 100
            expected_height = 80 + 8 + 50
            self.assertEqual(img.size, (expected_width, expected_height))
            # The gap at y=84 should be white
            self.assertEqual(img.getpixel((10, 84)), (255, 255, 255))


class FigureFactsJobTests(unittest.TestCase):
    def setUp(self):
        patcher = patch("server.figures.detect_figures", side_effect=lambda pages, **kwargs: [[] for _ in pages])
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_transcription_stores_figure_facts_unconfirmed(self):
        canned = [
            {
                "number": "1",
                "text": "직각삼각형 $ABC$에서 빗변의 길이를 구하시오.",
                "choices": [],
                "needs_figure": True,
                "figure_note": "삼각형 그림",
                "figure_facts": ["$AB=13$", "$\\angle C=90^\\circ$"],
            }
        ]
        generator = RecordingGenerator(canned=canned)
        running = RunningServer(generator)
        self.addCleanup(running.close)
        browser = running.browser

        ws = browser.worksheet()
        png = _make_png(200, 200)
        ws = browser.request(
            "POST",
            f"/api/worksheets/{ws['id']}/source",
            raw=png,
            headers={"Content-Type": "image/png", "X-File-Name": "page.png"},
        ).data

        res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"]})
        self.assertEqual(res.status, 202)
        resp = browser.events(res.data["jobId"])
        try:
            events = terminal(resp)
        finally:
            resp.close()

        self.assertEqual(events[-1]["state"], "completed")
        ws_after = browser.request("GET", f"/api/worksheets/{ws['id']}").data
        p = ws_after["problems"][0]
        self.assertTrue(p["needsFigure"])
        self.assertEqual(p["figureFacts"], ["$AB=13$", "$\\angle C=90^\\circ$"])
        self.assertFalse(p["figureFactsConfirmed"])
        self.assertFalse(p["confirmed"])

    def _figure_problem(self, browser, facts: list[str]) -> dict:
        """A confirmed problem that needs its figure, with the given facts read from it and not yet confirmed."""
        ws = browser.worksheet()
        ws = browser.request("POST", f"/api/worksheets/{ws['id']}/source", raw=_make_png(200, 200),
                             headers={"Content-Type": "image/png", "X-File-Name": "page.png"}).data
        ws["problems"][0]["text"] = "다음 그림에서 $x$를 구하시오."
        ws["problems"][0]["confirmed"] = True
        ws["problems"][0]["needsFigure"] = True
        ws["problems"][0]["figureFacts"] = facts
        ws["problems"][0]["figureFactsConfirmed"] = False
        return browser.patch(ws).data

    def _generate(self, browser, ws: dict) -> list[dict]:
        res = browser.request("POST", f"/api/worksheets/{ws['id']}/generate",
                              {"revision": ws["revision"], "problemIds": [ws["problems"][0]["id"]]})
        self.assertEqual(res.status, 202, res.data)
        resp = browser.events(res.data["jobId"])
        try:
            return terminal(resp)
        finally:
            resp.close()

    def test_needs_figure_without_any_facts_is_skipped_with_what_to_do(self):
        # Given: a figure the detector found on a text PDF, with nothing read from it (no facts, no graph choice)
        generator = RecordingGenerator()
        running = RunningServer(generator)
        self.addCleanup(running.close)
        browser = running.browser
        ws = self._figure_problem(browser, facts=[])
        # When
        events = self._generate(browser, ws)
        # Then: nothing can be solved safely; the reason says what to do and the generator is not called
        self.assertEqual(events[-1]["state"], "failed")
        self.assertEqual([m["reason"] for m in events[-1]["missed"]], ["figure"])
        self.assertIn("1번은 그림 조건이 없어 해설을 만들 수 없었어요.", events[-1]["message"])
        self.assertIn("그림 조건을 적고 확인", events[-1]["message"])
        self.assertEqual(len(generator.requests), 0)

    def test_needs_figure_with_unconfirmed_facts_is_drafted_and_marked_until_confirmed(self):
        # Given: facts the reader took from the figure, which the teacher has not confirmed yet
        generator = RecordingGenerator()
        running = RunningServer(generator)
        self.addCleanup(running.close)
        browser = running.browser
        ws = self._figure_problem(browser, facts=["$AB=10$"])
        # When
        events = self._generate(browser, ws)
        # Then: a draft is made from the facts, and carries the mark the screen and the approval gate read
        self.assertEqual(events[-1]["state"], "completed", events[-1])
        self.assertEqual(len(generator.requests), 1)
        self.assertTrue(pipeline_text(generator.requests[0].problem).endswith("[그림에서 읽은 조건]\n- $AB=10$"))
        ws = browser.request("GET", f"/api/worksheets/{ws['id']}").data
        problem = ws["problems"][0]
        self.assertIsNotNone(problem["solution"])
        self.assertTrue(problem["solution"]["unconfirmedFigureFacts"])
        # Approving it is refused until the facts are confirmed
        problem["solution"]["status"] = "approved"
        refused = browser.patch(ws)
        self.assertEqual(refused.status, 422, refused.data)
        self.assertEqual(refused.data["error"]["code"], "figure_unconfirmed")
        # Confirming the facts unchanged keeps the draft and clears the mark; then it can be approved
        problem["solution"]["status"] = "draft"
        problem["figureFactsConfirmed"] = True
        ws = browser.patch(ws).data
        self.assertIsNotNone(ws["problems"][0]["solution"])
        self.assertFalse(ws["problems"][0]["solution"]["unconfirmedFigureFacts"])
        ws["problems"][0]["solution"]["status"] = "approved"
        ws = browser.patch(ws).data
        self.assertEqual(ws["problems"][0]["solution"]["status"], "approved")
        # Editing a fact makes the explanation stale (a remake is asked), as any condition edit does
        ws["problems"][0]["figureFacts"] = ["$AB=12$"]
        ws = browser.patch(ws).data
        self.assertIsNone(ws["problems"][0]["solution"])

    def test_a_prepared_draft_for_unconfirmed_facts_carries_the_mark(self):
        # Given: a generator that names itself, so drafts are prepared while the teacher still checks (ADR-010)
        import threading
        import time
        calls: list[str] = []
        lock = threading.Lock()

        class Counting:
            cache_identity = "test-figures"

            def transcribe(self, user, image_png, key, figure_labels=None):
                return []

            def generate(self, user, request):
                with lock:
                    calls.append(pipeline_text(request.problem))
                return draft()

        running = RunningServer(Counting())
        self.addCleanup(running.close)
        browser = running.browser
        ws = self._figure_problem(browser, facts=["$AB=10$"])
        ws["audience"] = "m1s1"
        ws = browser.patch(ws).data
        for _ in range(100):
            if calls:
                break
            time.sleep(0.05)
        # Then: the draft was prepared from the unconfirmed facts, and the job that takes it marks it
        self.assertEqual(len(calls), 1, calls)
        self.assertIn("[그림에서 읽은 조건]", calls[0])
        events = self._generate(browser, ws)
        self.assertEqual(events[-1]["state"], "completed", events[-1])
        self.assertEqual(len(calls), 1)
        problem = browser.request("GET", f"/api/worksheets/{ws['id']}").data["problems"][0]
        self.assertTrue(problem["solution"]["unconfirmedFigureFacts"])

    def test_restoring_an_older_version_marks_and_demotes_an_unconfirmed_figure_explanation(self):
        # Review S3: restore copied an older version's problems as they were. A version saved before the mark existed
        # (approved explanation, figure facts unconfirmed, no mark) came back exportable on the server.
        from server.models import Worksheet
        from server.worksheets import record_version
        running = RunningServer(RecordingGenerator())
        self.addCleanup(running.close)
        browser = running.browser
        ws = browser.worksheet()
        owner = running.app.db.connection.execute("SELECT owner FROM worksheets WHERE id=?", (ws["id"],)).fetchone()["owner"]
        old = Worksheet.model_validate(ws).model_copy(update={"problems": [Problem(
            id="p1", number="1", text="다음 그림에서 $x$를 구하시오.", confirmed=True, needsFigure=True,
            figureFacts=["$AB=3$"], figureFactsConfirmed=False, solution=draft().model_copy(update={"status": "approved"}))]})
        with running.app.db.transaction() as db:
            record_version(db, owner, old, replace=True)
        current = browser.patch(dict(ws, title="새 제목")).data
        # When
        restored = browser.request("POST", f"/api/worksheets/{ws['id']}/restore",
                                   {"revision": current["revision"], "fromRevision": old.revision})
        # Then: the mark follows the problem, the approval waits for the confirmation, and nothing can be exported
        self.assertEqual(restored.status, 200, restored.data)
        for sheet in (restored.data, browser.request("GET", f"/api/worksheets/{ws['id']}").data):
            solution = sheet["problems"][0]["solution"]
            self.assertTrue(solution["unconfirmedFigureFacts"])
            self.assertEqual(solution["status"], "draft")
        from server.export_document import exportable
        with self.assertRaises(APIError):
            exportable(Worksheet.model_validate(restored.data))

    def test_needs_figure_with_confirmation_generates_with_facts_and_stacked_png(self):
        box1 = FigureBox(label="image", score=0.9, crop=(0.1, 0.1, 0.4, 0.3))
        box2 = FigureBox(label="chart", score=0.85, crop=(0.5, 0.5, 0.8, 0.7))
        canned = [
            {
                "number": "1",
                "text": "두 그림의 도형을 비교하시오.",
                "choices": [],
                "figures": ["그림1", "그림2"],
                "needs_figure": True,
                "figure_note": "그림 2개",
                "figure_facts": ["$AB=13$", "$\\angle C=90^\\circ$"],
            }
        ]
        generator = RecordingGenerator(canned=canned)
        running = RunningServer(generator)
        self.addCleanup(running.close)
        browser = running.browser

        ws = browser.worksheet()
        stored_png = _make_png(300, 300)
        ws = browser.request(
            "POST",
            f"/api/worksheets/{ws['id']}/source",
            raw=stored_png,
            headers={"Content-Type": "image/png", "X-File-Name": "page.png"},
        ).data

        # Transcribe with detected figures
        with patch("server.figures.detect_figures", return_value=[[box1, box2]]):
            res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"]})
            self.assertEqual(res.status, 202)
            resp = browser.events(res.data["jobId"])
            try:
                terminal(resp)
            finally:
                resp.close()

        ws = browser.request("GET", f"/api/worksheets/{ws['id']}").data
        self.assertEqual(len(ws["problems"][0]["assets"]), 2)

        # Teacher confirms both problem and figure facts
        ws["problems"][0]["confirmed"] = True
        ws["problems"][0]["figureFactsConfirmed"] = True
        ws = browser.patch(ws).data

        # Generate
        res = browser.request(
            "POST",
            f"/api/worksheets/{ws['id']}/generate",
            {"revision": ws["revision"], "problemIds": [ws["problems"][0]["id"]]},
        )
        self.assertEqual(res.status, 202)
        resp = browser.events(res.data["jobId"])
        try:
            events = terminal(resp)
        finally:
            resp.close()

        self.assertEqual(events[-1]["state"], "completed")
        self.assertEqual(len(generator.requests), 1)

        req = generator.requests[0]
        # Generator receives the stored problem; the harness turns the confirmed facts into conditions
        self.assertNotIn("[그림에서 읽은 조건]", req.problem.text)
        expected_facts_suffix = "\n\n[그림에서 읽은 조건]\n- $AB=13$\n- $\\angle C=90^\\circ$"
        self.assertTrue(pipeline_text(req.problem).endswith(expected_facts_suffix))

        # Generator receives figure_png whose size matches stacked crops with 8px gap
        self.assertIsNotNone(req.figure_png)
        crop1 = crop_png(stored_png, box1.crop)
        crop2 = crop_png(stored_png, box2.crop)
        with Image.open(io.BytesIO(crop1)) as img1, Image.open(io.BytesIO(crop2)) as img2:
            expected_w = max(img1.width, img2.width)
            expected_h = img1.height + 8 + img2.height

        with Image.open(io.BytesIO(req.figure_png)) as stacked_img:
            self.assertEqual(stacked_img.size, (expected_w, expected_h))


class LiveHarnessFigureImageTests(unittest.TestCase):
    def test_live_harness_creates_temp_file_and_deletes_after_generation(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            config = Config(data_path=Path(tmp_dir))
            dummy_png = _make_png(120, 80)

            # pipeline.generate is mocked below; a stub provider keeps the test free of OPENAI_API_KEY.
            harness = LiveHarness(config, provider=MagicMock(is_dev=False))
            self.addCleanup(harness.close)

            captured_path = {}

            def fake_generate(gen_req):
                img_path = gen_req.direction.get("figure_image")
                self.assertIsNotNone(img_path)
                p = Path(img_path)
                self.assertTrue(p.is_absolute())
                self.assertTrue(p.exists())
                self.assertEqual(p.read_bytes(), dummy_png)
                captured_path["path"] = p
                return SimpleNamespace(
                    state="draft_ready",
                    selected_path={"id": "s1", "name": "Sol", "final_answer": "42", "steps": []},
                    checks=[],
                    provenance={"verification_level": "verified", "provider_results": []},
                    document={},
                    narration=[],
                    extracted={},
                )

            harness.pipeline.generate = MagicMock(side_effect=fake_generate)

            user = User(id="teacher1", email="teacher@example.com")
            prob = Problem(
                id="p1",
                number="1",
                text="그림 문제",
                needsFigure=True,
                figureFacts=["$AB=10$"],
                figureFactsConfirmed=True,
                confirmed=True,
            )
            req = GenerationInput(
                problem=prob,
                key="job1:p1",
                frame="standard",
                figure_png=dummy_png,
            )

            solution = harness.generate(user, req)
            self.assertEqual(solution.finalAnswer, "42")

            # The temp file was checked during fake_generate, and MUST be gone afterwards
            self.assertIn("path", captured_path)
            self.assertFalse(captured_path["path"].exists())

    def test_live_harness_deletes_temp_file_on_error(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            config = Config(data_path=Path(tmp_dir))
            dummy_png = _make_png(100, 100)

            # pipeline.generate is mocked below; a stub provider keeps the test free of OPENAI_API_KEY.
            harness = LiveHarness(config, provider=MagicMock(is_dev=False))
            self.addCleanup(harness.close)

            captured_path = {}

            def fail_generate(gen_req):
                img_path = gen_req.direction.get("figure_image")
                p = Path(img_path)
                self.assertTrue(p.exists())
                captured_path["path"] = p
                raise RuntimeError("Pipeline crashed")

            harness.pipeline.generate = MagicMock(side_effect=fail_generate)

            user = User(id="teacher1", email="teacher@example.com")
            prob = Problem(
                id="p1",
                number="1",
                text="그림 문제",
                needsFigure=True,
                figureFacts=["$AB=10$"],
                figureFactsConfirmed=True,
                confirmed=True,
            )
            req = GenerationInput(
                problem=prob,
                key="job1:p1",
                frame="standard",
                figure_png=dummy_png,
            )

            with self.assertRaises(RuntimeError):
                harness.generate(user, req)

            # Even after error, temp file is deleted in finally
            self.assertIn("path", captured_path)
            self.assertFalse(captured_path["path"].exists())


if __name__ == "__main__":
    unittest.main()


class FigureChoiceTextTests(unittest.TestCase):
    def test_figure_choices_are_named_in_the_text_the_pipeline_solves(self):
        # QA 2026-11-24: choices ①~⑤ that are all figures left the solvers with no choices at all
        from server.models import Asset, SourceRef

        def asset(name: str, x: float) -> Asset:
            return Asset(id=name, problemId="p", contentHash="sha256:" + "0" * 64, mediaType="image/png",
                         source=SourceRef(sourceId="s", documentHash="sha256:" + "1" * 64, page=1,
                                          crop=(x, 0.1, x + 0.1, 0.5)))

        assets = [asset("body", 0.0), asset("c1", 0.2), asset("c2", 0.4)]
        problem = Problem(id="p", number="14", text="다음 중 물을 일정하게 넣을 때의 그래프에 알맞은 그릇은?", page=1,
                          assets=assets, sourceRefs=[a.source for a in assets], figureCaptions={"c1": "①", "c2": "②"})
        text = pipeline_text(problem)
        self.assertIn("[그림 선지]\n선지 ①, ②는 그림이다.", text)
        self.assertIn("위에서부터 차례로 문항 그림, ①, ②이다", text)

    def test_a_problem_without_figure_choices_keeps_its_text(self):
        problem = Problem(id="p", number="1", text="$2x+3=11$을 풀어라.", page=1)
        self.assertEqual(pipeline_text(problem), "$2x+3=11$을 풀어라.")


class StreamedFiguresTests(unittest.TestCase):
    def test_a_page_is_read_as_soon_as_its_figures_are_found(self):
        # The layout model took 1.2-2 s a page before any page was read (2026-11-24): reading now waits only for its
        # own page. The detector below hands over the page, then holds until the page is being read.
        import threading
        reading_started, seen = threading.Event(), []

        def detector(pages, on_page=None, **kwargs):
            on_page(0, [])
            seen.append(reading_started.wait(5))
            return [[] for _ in pages]

        class Generator(RecordingGenerator):
            def transcribe(self, user, image_png, key, figure_labels=None):
                reading_started.set()
                return [{"number": "1", "text": "$2x+3=11$을 풀어라.", "choices": []}]

        with patch("server.figures.detect_figures", side_effect=detector) as patched:
            patched.__signature__ = __import__("inspect").signature(detector)
            running = RunningServer(Generator())
            self.addCleanup(running.close)
            browser = running.browser
            ws = browser.worksheet()
            ws = browser.request("POST", f"/api/worksheets/{ws['id']}/source", raw=_make_png(200, 200),
                                 headers={"Content-Type": "image/png", "X-File-Name": "page.png"}).data
            res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"]})
            resp = browser.events(res.data["jobId"])
            try:
                events = terminal(resp)
            finally:
                resp.close()
        self.assertEqual(events[-1]["state"], "completed")
        self.assertEqual(seen, [True])


class FigureRereadTests(unittest.TestCase):
    def setUp(self):
        patcher = patch("server.figures.detect_figures", side_effect=lambda pages, **kwargs: [[] for _ in pages])
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_an_unverified_figure_problem_has_its_page_read_again_before_the_second_try(self):
        # QA 2026-11-24: a misread coordinate left a figure problem unverified on both tries
        from server.reasons import failure_error
        first = [{"number": "1", "text": "좌표평면 위의 점 중 옳은 것을 모두 고르면? (정답 2개)", "choices": [],
                  "needs_figure": True, "figure_note": "좌표평면", "figure_facts": ["점 $\\mathrm{E}$의 좌표는 $(-4,\\,-2)$이다"]}]
        second = [{**first[0], "figure_facts": ["점 $\\mathrm{E}$의 좌표는 $(-4,\\,-3)$이다"]}]

        class Generator(RecordingGenerator):
            def __init__(self):
                super().__init__()
                self.focused: list = []

            def transcribe(self, user, image_png, key, figure_labels=None, focus=None):
                if focus is not None:
                    self.focused.append(focus)
                    return second
                return first

            def generate(self, user, request):
                self.requests.append(request)
                if len(self.requests) == 1:
                    raise failure_error("no_verified_path")
                return draft()

        generator = Generator()
        running = RunningServer(generator)
        self.addCleanup(running.close)
        browser = running.browser
        ws = browser.worksheet()
        ws = browser.request("POST", f"/api/worksheets/{ws['id']}/source", raw=_make_png(200, 200),
                             headers={"Content-Type": "image/png", "X-File-Name": "page.png"}).data
        res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"]})
        stream = browser.events(res.data["jobId"])
        try:
            terminal(stream)
        finally:
            stream.close()
        ws = browser.request("GET", f"/api/worksheets/{ws['id']}").data
        ws["problems"][0]["confirmed"] = True
        ws["problems"][0]["figureFactsConfirmed"] = True
        ws = browser.patch(ws).data
        res = browser.request("POST", f"/api/worksheets/{ws['id']}/generate",
                              {"revision": ws["revision"], "problemIds": [ws["problems"][0]["id"]]})
        stream = browser.events(res.data["jobId"])
        try:
            final = terminal(stream)[-1]
        finally:
            stream.close()
        self.assertEqual(final["state"], "completed", final)
        self.assertEqual(generator.focused[0]["number"], "1")
        # the second try solved from the facts read again, and the worksheet holds them unconfirmed
        self.assertEqual(generator.requests[1].problem.figureFacts, second[0]["figure_facts"])
        problem = browser.request("GET", f"/api/worksheets/{ws['id']}").data["problems"][0]
        self.assertEqual(problem["figureFacts"], second[0]["figure_facts"])
        self.assertFalse(problem["figureFactsConfirmed"])
        self.assertTrue(problem["solution"]["unconfirmedFigureFacts"])


class PrefetchedFiguresTests(unittest.TestCase):
    def test_figures_found_at_upload_are_not_found_again_when_the_page_is_read(self):
        import threading
        calls, done = [], threading.Event()
        box = FigureBox(label="image", score=0.9, crop=(0.1, 0.1, 0.5, 0.5))

        def detector(pages, on_page=None, **kwargs):
            calls.append(len(pages))
            for index in range(len(pages)):
                on_page(index, [box])
            done.set()
            return [[box] for _ in pages]

        labels_seen = []

        class Generator(RecordingGenerator):
            def transcribe(self, user, image_png, key, figure_labels=None):
                labels_seen.append(figure_labels)
                return [{"number": "1", "text": "그림의 삼각형 넓이를 구하시오.", "choices": [], "figures": ["그림1"],
                         "needs_figure": True, "figure_facts": ["$\\overline{AB}=3$"]}]

        with patch("server.figures.detect_figures", side_effect=detector) as patched:
            patched.__signature__ = __import__("inspect").signature(detector)
            running = RunningServer(Generator(), prefetch_figures=True)
            self.addCleanup(running.close)
            browser = running.browser
            ws = browser.worksheet()
            ws = browser.request("POST", f"/api/worksheets/{ws['id']}/source", raw=_make_png(200, 200),
                                 headers={"Content-Type": "image/png", "X-File-Name": "page.png"}).data
            self.assertTrue(done.wait(5), "detection starts at upload")
            res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"]})
            resp = browser.events(res.data["jobId"])
            try:
                events = terminal(resp)
            finally:
                resp.close()
        self.assertEqual(events[-1]["state"], "completed")
        self.assertEqual(calls, [1])  # once, at upload
        self.assertEqual(labels_seen, [["그림1"]])


class PageReadAgainTests(unittest.TestCase):
    def setUp(self):
        patcher = patch("server.figures.detect_figures", side_effect=lambda pages, **kwargs: [[] for _ in pages])
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_page_whose_read_stalled_is_read_once_more(self):
        # Re-measure 2026-11-24: one stalled read left a page of a 20-page paper unread
        keys = []

        class Generator(RecordingGenerator):
            def transcribe(self, user, image_png, key, figure_labels=None):
                keys.append(key)
                if len(keys) == 1:
                    raise APIError(502, "transcription_failed", "문항을 읽지 못했어요. 직접 입력해 주세요.")
                return [{"number": "1", "text": "$2x+3=11$을 풀어라.", "choices": []}]

        running = RunningServer(Generator())
        self.addCleanup(running.close)
        browser = running.browser
        ws = browser.worksheet()
        ws = browser.request("POST", f"/api/worksheets/{ws['id']}/source", raw=_make_png(200, 200),
                             headers={"Content-Type": "image/png", "X-File-Name": "page.png"}).data
        res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"]})
        resp = browser.events(res.data["jobId"])
        try:
            events = terminal(resp)
        finally:
            resp.close()
        self.assertEqual(events[-1]["state"], "completed", events[-1])
        self.assertEqual(len(keys), 2)
        self.assertTrue(keys[1].endswith(":again"))
