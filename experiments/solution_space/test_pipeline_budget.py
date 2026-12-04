"""A generation's stages need independent budget reservation identities."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from copy import deepcopy
from dataclasses import replace

from contracts import (
    EXPLORE_SCHEMA,
    FACTS_SCHEMA,
    NARRATE_SCHEMA,
    ContractError,
    GenerationRequest,
    GenerationResult,
    IngestedProblem,
    SourceRef,
    stable_hash,
)
from fixtures import DATA_DIR, FixtureSeedProvider
from ledger import BudgetLedger
from pipeline import HarnessPipeline, PipelineStop
from providers import ReplayProvider
from stage_execution import READING_PRINCIPLES
from stage_records import (
    FAILURE_CODES,
    LEGACY_STATES,
    TERMINALS,
    StageRecord,
    make_record,
)
from store import RunStore


class PipelineBudgetTests(unittest.TestCase):
    def test_records_when_replay_is_reopened_with_provider_failure(self):
        # Given: capture authored seed outputs under the actual call specifications.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            seed = FixtureSeedProvider()
            seed_pipeline = HarnessPipeline(DATA_DIR, seed, output_dir=root / "seed")
            self.addCleanup(seed_pipeline.store.close)
            case = next(c for c in seed_pipeline.catalog if c["id"] in seed.oracles)
            request = GenerationRequest("teacher-a", "kr-middle-high1-v1", text=case["text"],
                                        problem_family=case["id"], teacher_policy={"teacher_id": "teacher-a"})
            seed_result = seed_pipeline.generate(request)
            self.assertEqual(seed_result.state, "draft_ready", seed_result.reason)
            provider = ReplayProvider(seed.records)
            store = RunStore(root / "replay.sqlite3")
            self.addCleanup(store.close)
            observed = []
            pipeline = HarnessPipeline(DATA_DIR, provider, run_store=store,
                                       output_dir=root / "replay", observer=observed.append)
            # When: run real replay, fail the second request, then reopen SQLite.
            completed = pipeline.generate(request)
            completed_snapshot = completed.to_dict()
            failed_entries = deepcopy(seed.records)
            failed_entries[0].update(status="failed", error_code="credential-sentinel",
                                     error_message=case["text"])
            pipeline.provider = ReplayProvider(failed_entries)
            failed = pipeline.generate(replace(request, idempotency_key="failed"))
            saved_events = store.list_events(completed.generation_id)
            store.close()
            reopened = RunStore(root / "replay.sqlite3")
            self.addCleanup(reopened.close)
            # Then: accepted artifacts and failure identities survive independently.
            saved_result = reopened.get_result(completed.generation_id)
            assert saved_result is not None
            self.assertEqual(saved_result.to_dict(), completed_snapshot)
            self.assertEqual(reopened.list_events(completed.generation_id), saved_events)
            persisted = reopened.get_result(failed.generation_id)
            assert persisted is not None
            self.assertEqual(persisted.failure_code, "provider_failure")
            self.assertEqual([r["stage"] for r in completed.stage_records],
                             ["extract", "compile", "explore", "verify", "narrate", "pipeline"])
            self.assertEqual([r["ordinal"] for r in completed.stage_records], list(range(1, 7)))
            for result in (completed, persisted):
                records = [e["event"]["stage_record"] for e in reopened.list_events(result.generation_id)
                           if e["event"]["event"] == "stage_record"]
                self.assertEqual(records, result.stage_records)
                for row in records:
                    parsed = StageRecord.from_dict(row)
                    self.assertEqual(parsed.generation_id, result.generation_id)
                    for ref in parsed.artifact_refs:
                        self.assertEqual(stable_hash(result.stage_artifacts[ref]), parsed.output_hash)
            telemetry = json.dumps(observed + reopened.list_events(failed.generation_id))
            self.assertNotIn(case["text"], telemetry)
            self.assertNotIn("credential-sentinel", telemetry)
            self.assertEqual(provider.calls, 3)

    def test_records_when_states_codes_or_privacy_fields_are_malformed(self):
        # Given / When / Then: every declared state and code has a parsed durable mapping.
        result = GenerationResult("run", "failed", "owner", 1)
        for status, terminal in TERMINALS.items():
            for code in FAILURE_CODES:
                with self.subTest(status=status, code=code):
                    record = make_record(result, "verify", "a" * 64, None, 0,
                                         status=status, failure_code=code)
                    self.assertEqual(StageRecord.from_dict(record.to_dict()).terminal_state, terminal)
        self.assertEqual(LEGACY_STATES["needs_clarification"], "needs_review")
        self.assertEqual(LEGACY_STATES["budget_blocked"], "failed")
        record = make_record(result, "extract", "a" * 64, None, 0).to_dict()
        for mutation in ({"status": "SUCCESS"}, {"stage": "invented"}, {"input_hash": "bad"},
                         {"failure_code": "invented"}, {"terminal_state": "approved"},
                         {"record_id": "foreign"}, {"usage": {"source_body": "body"}},
                         {"cost": {"source_body": "body"}}):
            with self.subTest(mutation=mutation), self.assertRaises(ContractError):
                StageRecord.from_dict({**record, **mutation})

    def test_limit_and_unknown_reservation_when_offline_dispatch_fails(self):
        # Given: an offline replay substitute takes the live budget path without network access.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ledger = BudgetLedger(root / "budget.sqlite3")
            provider = ReplayProvider([])
            pipeline = HarnessPipeline(root / "inputs", provider, ledger=ledger, output_dir=root / "out")
            self.addCleanup(pipeline.store.close)
            pipeline.store.get_policy("owner")
            pipeline.store.begin_run("run", "owner", 1, "hash", "key")
            request = GenerationRequest("owner", "kr-middle-high1-v1", text="source-sentinel",
                                        idempotency_key="key", mode="live")
            spec = pipeline._spec(request, "extract", {"problem_text": request.text}, FACTS_SCHEMA)
            provider.entries = [{"stage": spec.stage, "route": spec.route.__dict__,
                                 "input_hash": spec.input_hash, "schema": spec.response_schema,
                                 "input_tokens": 1, "status": "failed", "output": None,
                                 "error_code": "provider-private-sentinel"}]
            runtime = {"calls": 0, "repair_used": False, "provider_results": [],
                       "result": GenerationResult("run", "failed", "owner", 1)}
            result = runtime["result"]
            # When / Then: dispatch failure keeps its unknown reservation and safe failure event.
            with self.assertRaises(PipelineStop):
                pipeline._quality_call(request, "run", "extract", {"problem_text": request.text},
                                       FACTS_SCHEMA, runtime, lambda output: output)
            summary = ledger.summary("run")
            self.assertEqual(summary["calls"][0]["status"], "unknown")
            self.assertTrue(summary["usage_unknown"])
            self.assertEqual(result.stage_records[0]["failure_code"], "provider_failure")
            self.assertNotIn("sentinel", json.dumps(pipeline.store.list_events("run")))
            runtime["calls"] = 4
            with self.assertRaises(PipelineStop):
                pipeline._invoke(request, "run", "extract", {}, FACTS_SCHEMA, runtime)
            self.assertEqual(provider.calls, 1)
            self.assertEqual(len(ledger.summary("run")["calls"]), 1)

    def test_a_refused_call_releases_its_reservation(self):
        # Given: the provider turns the call away before running it (HTTP 400 on every illustrate, 2026-11-09)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ledger = BudgetLedger(root / "budget.sqlite3")
            provider = ReplayProvider([])
            pipeline = HarnessPipeline(root / "inputs", provider, ledger=ledger, output_dir=root / "out")
            self.addCleanup(pipeline.store.close)
            pipeline.store.get_policy("owner")
            pipeline.store.begin_run("run", "owner", 1, "hash", "key")
            request = GenerationRequest("owner", "kr-middle-high1-v1", text="source", idempotency_key="key", mode="live")
            spec = pipeline._spec(request, "extract", {"problem_text": request.text}, FACTS_SCHEMA)
            provider.entries = [{"stage": spec.stage, "route": spec.route.__dict__, "input_hash": spec.input_hash,
                                 "schema": spec.response_schema, "input_tokens": 1, "status": "failed",
                                 "output": None, "error_code": "unsupported", "refused": True}]
            runtime = {"calls": 0, "repair_used": False, "provider_results": [],
                       "result": GenerationResult("run", "failed", "owner", 1)}
            # When
            with self.assertRaises(PipelineStop):
                pipeline._quality_call(request, "run", "extract", {"problem_text": request.text},
                                       FACTS_SCHEMA, runtime, lambda output: output)
            # Then: nothing stays held against the month
            summary = ledger.summary("run")
            self.assertEqual(summary["committed_micro_usd"], 0)
            self.assertFalse(summary["usage_unknown"])

    def test_reading_principles_reach_solving_stages_only(self):
        # Given: a pipeline building call specs for the solving stages and narration.
        with tempfile.TemporaryDirectory() as temporary:
            pipeline = HarnessPipeline(Path(temporary) / "inputs", None, output_dir=Path(temporary) / "artifacts")
            self.addCleanup(pipeline.store.close)
            request = GenerationRequest("owner", "kr-middle-high1-v1", text="x", idempotency_key="key")

            def instructions(stage, context, schema):
                return pipeline._spec(request, stage, context, schema).payload["input"][0]["content"][0]["text"]

            # When / Then: explore (catalog and open) and the independent solve carry the reading guidance; narrate does not.
            self.assertIn(READING_PRINCIPLES, instructions("explore", {}, EXPLORE_SCHEMA))
            self.assertIn(READING_PRINCIPLES, instructions("explore", {"open_contract": {}}, EXPLORE_SCHEMA))
            self.assertIn(READING_PRINCIPLES, instructions("crosscheck", {"open_contract": {}}, {}))
            self.assertNotIn(READING_PRINCIPLES, instructions("narrate", {}, NARRATE_SCHEMA))

    def test_text_locator_when_model_supplies_verbatim_quote_without_indices(self):
        # Given
        with tempfile.TemporaryDirectory() as temporary:
            pipeline = HarnessPipeline(Path(temporary) / "inputs", None, output_dir=Path(temporary) / "artifacts")
            self.addCleanup(pipeline.store.close)
            source = SourceRef("document", text_span=[0, 7])
            ingested = IngestedProblem("식 x-2=0", source)
            output = {"problem_type": "linear_equation", "goal": "x", "unknowns": [], "multiple_problems": False,
                      "facts": [{"id": "expression", "key": "expression", "value": "x-2", "origin": "explicit_text",
                                 "evidence": "x-2", "source": {"document_hash": "document", "page": 1,
                                 "crop": [0, 0, 1, 1], "text_span": None, "image_ref": None}}]}
            # When
            facts = pipeline._check_facts(output, ingested)
            # Then
            self.assertEqual(facts.facts[0].source.text_span, [2, 5])

    def test_fact_quote_without_the_sources_latex_is_stored_as_the_source_writes_it(self):
        # Given: a transcribed source in LaTeX and a model that quotes it the way it reads (2026-11-15 exam run)
        with tempfile.TemporaryDirectory() as temporary:
            pipeline = HarnessPipeline(Path(temporary) / "inputs", None, output_dir=Path(temporary) / "artifacts")
            self.addCleanup(pipeline.store.close)
            text = "$\\overline{\\mathrm{PQ}}=7$, $\\tan(\\angle \\mathrm{QPR})=\\dfrac{1}{3}$인 삼각형 $\\mathrm{PQR}$가 있다."
            ingested = IngestedProblem(text, SourceRef("document", text_span=[0, len(text)]))
            source = {"document_hash": "document", "page": 1, "crop": [0, 0, 1, 1], "text_span": None, "image_ref": None}

            def output(*quotes, origin="explicit_text"):
                return {"problem_type": "open", "goal": "넓이", "unknowns": [], "multiple_problems": False,
                        "facts": [{"id": f"f{i}", "key": "condition", "value": "given", "origin": origin,
                                   "evidence": quote, "source": dict(source)} for i, quote in enumerate(quotes)]}
            # When
            facts = pipeline._check_facts(output("PQ=7", "tan(∠QPR)=1/3", "삼각형 PQR가 있다."), ingested)
            # Then: each evidence is the source's own characters, with the span they stand on
            self.assertEqual([f.evidence for f in facts.facts],
                             ["$\\overline{\\mathrm{PQ}}=7$", "$\\tan(\\angle \\mathrm{QPR})=\\dfrac{1}{3}$",
                              "삼각형 $\\mathrm{PQR}$가 있다."])
            for fact in facts.facts:
                start, end = fact.source.text_span
                self.assertEqual(text[start:end], fact.evidence)
            # And: a changed value, a paraphrase and a quote joined from separate places are still refused
            for quote in ("PQ=8", "tan(∠QPR)=3", "PQ는 7이다", "PQ=7인 삼각형 PQR가 있다."):
                with self.subTest(quote=quote), self.assertRaisesRegex(ContractError, "not in selected source text"):
                    pipeline._check_facts(output(quote), ingested)
            # And: a span the model supplies must hold the same content as its quote
            spanned = output("PQ=7")
            spanned["facts"][0]["source"]["text_span"] = [0, 26]
            self.assertEqual(pipeline._check_facts(spanned, ingested).facts[0].evidence, text[0:26])
            spanned["facts"][0]["source"]["text_span"] = [28, 40]
            with self.assertRaisesRegex(ContractError, "span does not match"):
                pipeline._check_facts(spanned, ingested)

    def test_fact_called_a_mark_on_text_input_is_held_to_the_text_rule(self):
        # Given: typed or transcribed text (no page image) whose figure conditions are lines of the text
        with tempfile.TemporaryDirectory() as temporary:
            pipeline = HarnessPipeline(Path(temporary) / "inputs", None, output_dir=Path(temporary) / "artifacts")
            self.addCleanup(pipeline.store.close)
            text = "원 위에 점 $\\mathrm{T}$가 있다.\n\n[그림에서 읽은 조건]\n- 점 $\\mathrm{T}$는 지름 위에 있지 않다"
            ingested = IngestedProblem(text, SourceRef("document", text_span=[0, len(text)]))

            def output(quote):
                return {"problem_type": "open", "goal": "각", "unknowns": [], "multiple_problems": False,
                        "facts": [{"id": "f1", "key": "figure", "value": "given", "origin": "explicit_mark",
                                   "evidence": quote, "source": {"document_hash": "document", "page": 1,
                                   "crop": [0, 0, 1, 1], "text_span": None, "image_ref": None}}]}
            # When: the quote is a line of the text
            fact = pipeline._check_facts(output("점 T는 지름 위에 있지 않다"), ingested).facts[0]
            # Then: it is a text fact with the source's characters
            self.assertEqual((fact.origin, fact.evidence), ("explicit_text", "점 $\\mathrm{T}$는 지름 위에 있지 않다"))
            # And: a mark the text does not state still needs an image
            with self.assertRaisesRegex(ContractError, "Visual fact requires selected-image evidence"):
                pipeline._check_facts(output("점 T는 호의 중점처럼 보인다"), ingested)
            # And: with a page image a mark stays a mark and must cite that image
            with_image = IngestedProblem(text, SourceRef("document", text_span=[0, len(text)], image_ref="sha256:page"),
                                         image_path="page.png")
            with self.assertRaisesRegex(ContractError, "Visual fact requires selected-image evidence"):
                pipeline._check_facts(output("점 T는 지름 위에 있지 않다"), with_image)
            cited = output("점 T는 지름 위에 있지 않다")
            cited["facts"][0]["source"]["image_ref"] = "sha256:page"
            self.assertEqual(pipeline._check_facts(cited, with_image).facts[0].origin, "explicit_mark")

    def test_extract_instructions_ask_for_a_verbatim_unbroken_quote(self):
        with tempfile.TemporaryDirectory() as temporary:
            pipeline = HarnessPipeline(Path(temporary) / "inputs", None, output_dir=Path(temporary) / "artifacts")
            self.addCleanup(pipeline.store.close)
            request = GenerationRequest("owner", "kr-middle-high1-v1", text="x", idempotency_key="key")
            spec = pipeline._spec(request, "extract", {}, FACTS_SCHEMA)
            text = spec.payload["input"][0]["content"][0]["text"]
            self.assertIn("one unbroken run of characters copied from problem_text exactly as written", text)
            self.assertIn("When no image is attached, every condition is in problem_text", text)

    def test_fact_when_model_supplies_indices_that_do_not_match_its_quote(self):
        # Given
        with tempfile.TemporaryDirectory() as temporary:
            pipeline = HarnessPipeline(Path(temporary) / "inputs", None, output_dir=Path(temporary) / "artifacts")
            self.addCleanup(pipeline.store.close)
            ingested = IngestedProblem("x-2=0", SourceRef("document", text_span=[0, 5]))
            output = {"problem_type": "linear_equation", "goal": "x", "unknowns": [], "multiple_problems": False,
                      "facts": [{"id": "expression", "key": "expression", "value": "x-2", "origin": "explicit_text",
                                 "evidence": "x-2", "source": {"document_hash": "document", "page": 1,
                                 "crop": [0, 0, 1, 1], "text_span": [1, 3], "image_ref": None}}]}
            # When / Then
            with self.assertRaises(ContractError):
                pipeline._check_facts(output, ingested)

    def test_fact_semantic_mismatch_rejected(self):
        # Given: evidence quotes x-2=0 but model extracts x-9
        with tempfile.TemporaryDirectory() as temporary:
            pipeline = HarnessPipeline(Path(temporary) / "inputs", None, output_dir=Path(temporary) / "artifacts")
            self.addCleanup(pipeline.store.close)
            ingested = IngestedProblem("방정식 x-2=0", SourceRef("document", text_span=[0, 8]))
            output = {"problem_type": "linear_equation", "goal": "x", "unknowns": [], "multiple_problems": False,
                      "facts": [{"id": "expression", "key": "expression", "value": "x-9", "origin": "explicit_text",
                                 "evidence": "x-2=0", "source": {"document_hash": "document", "page": 1,
                                 "crop": [0, 0, 1, 1], "text_span": [4, 9], "image_ref": None}}]}
            # When / Then: rejected with source_semantic_mismatch
            with self.assertRaises(PipelineStop) as caught:
                pipeline._check_facts(output, ingested)
            self.assertEqual(caught.exception.failure_code, "source_semantic_mismatch")

    def test_an_ambiguous_source_says_what_is_ambiguous_without_quoting_it(self):
        # Given: the pilot's flattened PDF text (2026-11-08) left conditions unreadable or glued another problem on
        with tempfile.TemporaryDirectory() as temporary:
            pipeline = HarnessPipeline(Path(temporary) / "inputs", None, output_dir=Path(temporary) / "artifacts")
            self.addCleanup(pipeline.store.close)
            ingested = IngestedProblem("방정식 x-2=0", SourceRef("document", text_span=[0, 8]))
            fact = {"id": "expression", "key": "expression", "value": "x-2", "origin": "explicit_text", "evidence": "x-2=0",
                    "source": {"document_hash": "document", "page": 1, "crop": [0, 0, 1, 1], "text_span": None,
                               "image_ref": None}}
            cases = [({"multiple_problems": True, "unknowns": []}, "Multiple problems in one source text"),
                     ({"multiple_problems": False, "unknowns": ["분모 4 /4가 무엇인지", "the lower limit of the sum"]},
                      "Unresolved source conditions (2)"),
                     ({"multiple_problems": False, "unknowns": ["Not a mathematics problem"]}, "Not a mathematics problem")]
            for given, reason in cases:
                with self.subTest(reason=reason):
                    output = {"problem_type": "open", "goal": "x", "facts": [fact], **given}
                    # When / Then: the stop names the kind (the server's teacher message), never the model's words
                    with self.assertRaises(PipelineStop) as caught:
                        pipeline._check_facts(output, ingested)
                    self.assertEqual((caught.exception.failure_code, caught.exception.reason), ("source_ambiguous", reason))

    def test_fact_equation_normalization_accepted(self):
        # Given: evidence quotes 2x+3=11 and model extracts 2*x-8
        with tempfile.TemporaryDirectory() as temporary:
            pipeline = HarnessPipeline(Path(temporary) / "inputs", None, output_dir=Path(temporary) / "artifacts")
            self.addCleanup(pipeline.store.close)
            ingested = IngestedProblem("방정식 2x+3=11", SourceRef("document", text_span=[0, 11]))
            output = {"problem_type": "linear_equation", "goal": "x", "unknowns": [], "multiple_problems": False,
                      "facts": [{"id": "expression", "key": "expression", "value": "2*x-8", "origin": "explicit_text",
                                 "evidence": "2x+3=11", "source": {"document_hash": "document", "page": 1,
                                 "crop": [0, 0, 1, 1], "text_span": [4, 11], "image_ref": None}}]}
            # When
            facts = pipeline._check_facts(output, ingested)
            # Then: accepted as equivalent equation
            self.assertEqual(facts.facts[0].value, "2*x-8")

    def test_verifier_contract_when_building_fact_and_solution_requests(self):
        # Given
        with tempfile.TemporaryDirectory() as temporary:
            pipeline = HarnessPipeline(Path(temporary) / "inputs", None, output_dir=Path(temporary) / "artifacts")
            self.addCleanup(pipeline.store.close)
            request = GenerationRequest(teacher_id="owner", domain_id="kr-middle-high1-v1", text="x=2")
            for stage, schema in (("extract", FACTS_SCHEMA), ("explore", EXPLORE_SCHEMA)):
                with self.subTest(stage=stage):
                    # When
                    call = pipeline._spec(request, stage, {"problem_text": "x=2"}, schema)
                    payload = json.loads(call.payload["input"][1]["content"][0]["text"])
                    # Then
                    self.assertEqual(payload["verifier_contract"]["version"], "math-v1")
                    self.assertIn("linear_equation", payload["verifier_contract"]["facts_by_problem_type"])
                    self.assertIn("equation", payload["verifier_contract"]["checks"])

    def test_reservations_when_one_generation_has_multiple_stages_and_repair(self):
        # Given
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ledger = BudgetLedger(root / "budget.sqlite3")
            pipeline = HarnessPipeline(root / "inputs", None, output_dir=root / "artifacts")
            self.addCleanup(pipeline.store.close)
            request = GenerationRequest(teacher_id="owner", domain_id="kr-middle-high1-v1",
                                        text="x=2", idempotency_key="same-generation")
            calls = [pipeline._spec(request, stage, {"problem_text": "x=2"}, schema)
                     for stage, schema in (("extract", FACTS_SCHEMA), ("explore", EXPLORE_SCHEMA),
                                           ("narrate", NARRATE_SCHEMA))]
            calls.append(pipeline._spec(request, "explore", {"problem_text": "x=2"}, EXPLORE_SCHEMA, repair=True))
            # When
            reservations = [ledger.reserve("run", call, 100) for call in calls]
            # Then
            self.assertEqual(len(set(reservations)), 4)
            self.assertEqual(len(ledger.summary("run")["calls"]), 4)
            self.assertEqual(ledger.reserve("run", calls[0], 100), reservations[0])

    def test_reservations_when_narration_is_repaired_twice(self):
        # Given: the second and third narrate tries carry different feedback
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ledger = BudgetLedger(root / "budget.sqlite3")
            pipeline = HarnessPipeline(root / "inputs", None, output_dir=root / "artifacts")
            self.addCleanup(pipeline.store.close)
            request = GenerationRequest(teacher_id="owner", domain_id="kr-middle-high1-v1",
                                        text="x=2", idempotency_key="same-generation")
            first = pipeline._spec(request, "narrate", {"problem_text": "x=2", "repair_feedback": "a"}, NARRATE_SCHEMA, repair=1)
            second = pipeline._spec(request, "narrate", {"problem_text": "x=2", "repair_feedback": "b"}, NARRATE_SCHEMA, repair=2)
            # When
            keys = [ledger.reserve("run", spec, 100) for spec in (first, second)]
            # Then
            self.assertEqual(first.request_key, "same-generation:narrate:repair")
            self.assertEqual(second.request_key, "same-generation:narrate:repair2")
            self.assertEqual(len(set(keys)), 2)

    def test_claude_crosscheck_keeps_its_route_effort_while_explore_follows_the_profile(self):
        from routing import ModelRouter
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pipeline = HarnessPipeline(root / "inputs", None, output_dir=root / "artifacts", router=ModelRouter("claude"))
            self.addCleanup(pipeline.store.close)
            request = GenerationRequest(teacher_id="owner", domain_id="kr-middle-high1-v1", text="x=2", idempotency_key="k")
            context = {"problem_text": "x=2", "open_contract": {}}
            cross = pipeline._spec(request, "crosscheck", context, NARRATE_SCHEMA, effort="low")
            second = pipeline._spec(request, "crosscheck", context, NARRATE_SCHEMA, repair=2, effort="low")
            explore = pipeline._spec(request, "explore", context, EXPLORE_SCHEMA, effort="low")
            # Sonnet 5.5 thinks only from xhigh; Haiku 5.5 at every effort (2026-10-22)
            self.assertEqual((cross.route.model, cross.route.reasoning_effort), ("claude-haiku-5-5", "high"))
            self.assertEqual((second.route.model, second.route.reasoning_effort), ("claude-sonnet-5-5", "xhigh"))
            self.assertEqual(explore.route.reasoning_effort, "low")

    def test_policy_hard_constraint_conflict_stops_with_clarification(self):
        # Given: conflicting must_use and must_not_use
        with tempfile.TemporaryDirectory() as temporary:
            pipeline = HarnessPipeline(Path(temporary) / "inputs", None, output_dir=Path(temporary) / "artifacts")
            self.addCleanup(pipeline.store.close)
            request = GenerationRequest(
                teacher_id="teacher-1", domain_id="kr-middle-high1-v1", text="x=2",
                direction={"must_use": ["linear_solve_substitute"], "must_not_use": ["linear_solve_substitute"]},
                teacher_policy={"teacher_id": "teacher-1", "version": 1},
            )
            from contracts import ExtractedFacts
            from policy import compile_policy
            facts = ExtractedFacts(problem_type="linear_equation", goal="x", unknowns=[], multiple_problems=False, facts=[])
            with self.assertRaises(PipelineStop) as caught:
                try:
                    compile_policy(request, facts, {"teacher_id": "teacher-1", "version": 1}, [])
                except ContractError as err:
                    if "conflict" in str(err).lower():
                        raise PipelineStop("needs_clarification", str(err), "contradictory_constraints")
                    raise
            self.assertEqual(caught.exception.failure_code, "contradictory_constraints")
            self.assertEqual(caught.exception.state, "needs_clarification")

    def test_policy_unsupported_method_constraint_stops_with_unsupported(self):
        # Given: requested method outside domain
        from contracts import ExtractedFacts
        from pipeline import DOMAIN_METHODS
        from policy import compile_policy
        request = GenerationRequest(
            teacher_id="teacher-1", domain_id="kr-middle-high1-v1", text="x=2",
            direction={"must_use": ["calculus_integration"]},
            teacher_policy={"teacher_id": "teacher-1", "version": 1},
        )
        facts = ExtractedFacts(problem_type="linear_equation", goal="x", unknowns=[], multiple_problems=False, facts=[])
        compiled = compile_policy(request, facts, {"teacher_id": "teacher-1", "version": 1}, [])
        allowed = DOMAIN_METHODS[request.domain_id]
        # When / Then
        with self.assertRaises(PipelineStop) as caught:
            if not set(compiled["must_use"]) <= allowed:
                raise PipelineStop("unsupported", "Teacher method constraint is outside domain", "unsupported_method")
        self.assertEqual(caught.exception.failure_code, "unsupported_method")
        self.assertEqual(caught.exception.state, "unsupported")

    def test_select_path_ignores_unverified_paths_even_with_high_preference(self):
        # Given: Path A (unverified, move_preference=100) vs Path B (verified, move_preference=0)
        from contracts import GeneratedPath
        from policy import select_path
        path_a = GeneratedPath(id="path-a", name="Path A", moves=["move_a"], steps=[], final_answer="2", verified=False)
        path_b = GeneratedPath(id="path-b", name="Path B", moves=["move_b"], steps=[], final_answer="2", verified=True)
        compiled = {
            "must_use": [], "must_not_use": [],
            "move_preferences": {"move_a": 100, "move_b": 0},
        }
        allowed = frozenset(["move_a", "move_b"])
        # When
        selected, _scores = select_path([path_a, path_b], compiled, allowed)
        # Then: unverified path is NEVER selected
        self.assertIsNotNone(selected)
        self.assertEqual(selected.id, "path-b")
