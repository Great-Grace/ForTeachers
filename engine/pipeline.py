"""Auditable local orchestration; required checks cannot be bypassed by hooks."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from time import monotonic
from typing import Any, NamedTuple

from audience import (
    GRADE_KINDS,
    audience_reports,
    audience_unit_guide,
    explore_audience_context,
    extraction_direction,
    resolve_audience,
)
from block_revision import BlockRevision
from conics import stated_conics
from contracts import (
    EXPLORE_SCHEMA,
    FACTS_SCHEMA,
    PROMPT_VERSION,
    SCHEMA_VERSION,
    CheckReport,
    ContractError,
    ExtractedFacts,
    GenerationRequest,
    GenerationResult,
    stable_hash,
)
from curriculum_levels import audience_label as label_of_audience
from curriculum_levels import focus_audience
from doc_narration import (
    NARRATE_DOC_SCHEMA,
    density_instructions,
    formula_shown,
    frame_instructions,
    plan_instructions,
)
from evidence_match import locate, same_content
from generation_steps import (
    ExplanationPlan,
    explanation_depth,
    first_profile,
    guessed_source,
    narration_check,
    plan_explanation,
    release_level,
    release_state,
)
from graph_choices import GRAPH_CHOICE_TASK, read_graph_choice, resolve_graph_choice
from graph_scene import graph_scene
from ingestion import IngestionError, ingest
from method_levels import (
    CLASSIFY_SCHEMA,
    check_classification,
    classify_context,
    method_reports,
)
from open_stages import OpenStages, read_paths, still_eligible
from open_verification import figure_length_notes, normalize_moves, unused_conditions
from page_figures import PageFigures
from page_transcription import PageTranscription
from policy import compile_policy, prompt_policy, select_path
from problem_profile import (
    at_least_xhigh,
    path_budget,
    requested_depth,
    solve_plan,
    standardness,
)
from routing import ModelRouter
from run_frame import RunFrame
from scene import (
    SCENE_SCHEMA,
    check_scene,
    decoration_note,
    salvage_scene,
    wants_drawing,
)
from scene_geometry import _coords
from scene_schema import MAX_LISTED_FUNCTIONS, point_names, with_listed_functions
from scene_stated import (
    listed_functions,
    piecewise_texts,
    problem_functions,
    problem_piecewise,
)
from scene_told import adds_to_figure
from stage_execution import REVISE_TIMEOUT, StageExecution, StageRuntime
from stage_execution import PipelineStop as PipelineStop  # noqa: PLC0414 - explicit re-export
from stage_records import LEGACY_STATES
from store import RunStore, StoreConflictError, StoreValidationError
from verification import (
    DOMAIN_METHODS,
    METHODS,
    PROBLEM_METHODS,
    check_source_semantics,
    verify_path,
)


class Explored(NamedTuple):
    """What exploration and verification hand to path selection; levels is None on the catalog path."""
    paths: list
    eligible: list
    reports: list
    levels: dict | None
    open_mode: bool


@dataclass
class _Run:
    """What one generation carries from phase to phase."""
    request: GenerationRequest
    result: GenerationResult
    runtime: StageRuntime
    request_hash: str
    stage: str = "pipeline"  # the stage a failure is charged to
    started: bool = False  # the store holds this run's row, which must be closed
    policy: dict = field(default_factory=dict)
    ingested: Any = None
    solved_key: str | None = None
    solved: dict | None = None  # a verified solution kept from a run whose explanation failed
    case_id: str | None = None
    facts: Any = None
    target: str = ""  # the audience the explanation is written for
    audience: str = ""  # the problem's own semester within it
    requested: str | None = None  # the depth the teacher asked for
    pre: dict = field(default_factory=dict)
    solve_plan: dict = field(default_factory=dict)
    compiled: dict = field(default_factory=dict)
    allowed: frozenset = frozenset()
    graph_choice: dict | None = None
    explored: Explored | None = None
    kept: Explored | None = None
    selected: Any = None
    scores: Any = None
    locked: str = ""
    explanation: ExplanationPlan | None = None

    @property
    def run_id(self) -> str:
        return self.result.generation_id


# What extract is told about a figure sent with the problem's text. The text already lists what the page reading took
# from the figure, and facts are held to quotes of the text (_check_facts), so the image is for understanding those
# lines; a condition only the image shows can be given as derived, which a teacher then compares with the original.
EXTRACT_FIGURE = ("The attached image shows the figure of this problem. Use it to understand what problem_text says "
                  "about the figure. Facts still quote problem_text with origin explicit_text, including the lines "
                  "that list what was read from the figure; do not list again what the figure merely shows. Only a "
                  "condition the problem needs that the image shows and problem_text states nowhere is a fact with "
                  "origin derived.")
SOLVED_KEPT = 256  # verified solutions whose explanation failed, kept in memory for the next try


def _listed_functions(selected, facts, problem_text: str = "", steps: list[str] | None = None) -> list[str]:
    """The functions the problem and the solution state, as the illustrate call may pick them (@0, @1, ...): a
    model that re-typed a function got it wrong in 44 of 338 rejection reasons (FIGURE_STRATEGY.md section 1)."""
    return listed_functions(problem_functions(facts, selected, problem_text, steps), MAX_LISTED_FUNCTIONS)


def _scene_context(selected, facts, problem_text: str, steps: list[str], *, with_figure: bool) -> dict:
    """What the illustrate call is given."""
    context = {"problem_text": problem_text, "facts": [asdict(f) for f in facts.facts],
               "selected_path": {"steps": [{"id": s.id, "claim": s.claim, "math": s.math} for s in selected.steps],
                                 "final_answer": selected.final_answer},
               "steps_text": steps, "functions": _listed_functions(selected, facts, problem_text, steps),
               "point_names": point_names([problem_text, *steps])}
    if with_figure:
        context["figure"] = "The attached image is the problem's figure; keep its layout and point names."
    return context


def _graph_scene(selected, facts, problem_text: str, *, has_image: bool) -> dict | None:
    """The drawing put together without a model, for a problem about the functions it states (graph_scene)."""
    texts = []
    for fact in facts.facts:
        value = fact.value if isinstance(fact.value, str) else ""
        if value and "=" not in value and ("function" in str(fact.key) or "함수" in str(fact.key)):
            value = f"y={value}"  # extraction often keeps only the right-hand side of a function
        texts.append(value)
    return graph_scene(texts, [step.math or "" for step in selected.steps], problem_text, has_image=has_image,
                       piecewise=problem_piecewise(facts, selected, problem_text))


def _note_scene(provenance: dict, scene: dict | None, path=None) -> None:
    """What the run says about its drawing: drawn (with what was fixed or dropped on the way) or not needed, and
    the steps whose lengths the drawn figure does not bear out (for the teacher to look at, never a failure)."""
    provenance["illustration"] = "drawn" if scene else "not_needed"
    if scene:
        provenance["illustration_fixed"] = scene.get("auto_fixed") or []
        provenance["illustration_dropped"] = scene.get("dropped") or []
        if path is not None and (notes := figure_length_notes(_coords(scene), path)):
            provenance["figure_lengths"] = notes


def _scene_checks(selected, facts, problem_text: str, steps: list[str], *, frame: str, max_frames: int):
    """check_scene and salvage_scene with everything but the scene itself bound: the lengths the figure states, the
    functions and conics the facts and the steps name, the explanation's text and steps, and the stage cap."""
    stated = [str(f.value) for f in facts.facts] + [step.math for step in selected.steps if step.math]
    functions = problem_functions(facts, selected, problem_text, steps)
    figure_facts = [line for line in problem_text.splitlines() if "\\overline" in line]
    shared = {"step_ids": [step.id for step in selected.steps],
              "step_math": [step.math or "" for step in selected.steps],
              "max_frames": max_frames, "frame": frame, "conics": stated_conics(stated),
              "stated": piecewise_texts(facts.facts), "piecewise": problem_piecewise(facts, selected, problem_text)}

    listed = listed_functions(functions, MAX_LISTED_FUNCTIONS)

    def check(output, **options):
        return check_scene(with_listed_functions(output, listed), figure_facts, functions, steps, problem_text,
                           **options, **shared)

    def salvage(output):
        return salvage_scene(with_listed_functions(output, listed), figure_facts, functions, steps, problem_text,
                             **shared)

    return check, salvage


def _draws(output) -> bool:
    return isinstance(output, dict) and bool(output.get("draw"))


class _SceneAttempts:
    """The illustrate stage's check, called with each attempt's output. The first scene is sent back for repair when
    an addition is untied; later attempts may drop untied additions or clean the first scene instead of losing the
    whole figure. When every attempt still fails, the largest valid part is kept: later stages are dropped and
    renumbered, and stage 0 survives alone. A staged scene ties each addition to its own step's text, not to any
    step of the explanation."""
    # What another model attempt can fix; everything else has had its deterministic fixes already
    MODEL_FIXABLE = ("does not print", "never names it", "auxiliary line", "auxiliary point")

    def __init__(self, check, salvage, provenance: dict, attempts: int):
        self.check, self.salvage, self.provenance, self.attempts = check, salvage, provenance, attempts
        self.attempted: list = []

    def __call__(self, output):
        """The checks build the renderer's own model, which refuses what the wire schema allows (four curves
        where it holds three). Unguarded, that error left the stage as a plain failure and threw away a verified,
        narrated explanation (2026-11-15); it is a rejected drawing like any other."""
        try:
            return self._checked(output)
        except ContractError:
            raise
        except (ValueError, TypeError, KeyError, IndexError) as error:
            raise ContractError("Scene is outside what the drawing stage can hold") from error

    def _checked(self, output):
        self.attempted.append(output)
        try:
            if len(self.attempted) == 1:
                return self._first(output)
            scene = self._later(output)
        except ContractError as error:
            salvaged = self._salvaged(error)
            if salvaged is None:
                raise
            return salvaged
        if scene and scene.get("dropped"):
            self.provenance["illustration_dropped"] = scene["dropped"]
        if scene and scene.get("auto_fixed"):
            self.provenance["illustration_fixed"] = scene["auto_fixed"]
        return scene

    def _first(self, output):
        """The first scene as it is, or with only the model's own decoration removed when that alone makes it pass."""
        try:
            return self.check(output)
        except ContractError as first_error:
            pruned = self._decoration_only(output)
            if pruned is None:
                raise first_error from None
            self.provenance["illustration_dropped"] = pruned.get("dropped") or []
            return pruned

    def _decoration_only(self, output):
        """The first scene with only the model's own auxiliary decoration removed, when that alone makes it pass:
        an auxiliary point, line, circle or curve no step names or uses, and what hung on it. Asking the model
        again for this cost a whole figure call (9 of 27 figure calls were retries, 2/3 of the stage's cost, in
        the 2027 수능 round). A drawn point the steps may call by another name still goes back for renaming."""
        try:
            scene = self.check(output, drop_untied=True)
        except ContractError:
            return None
        dropped = (scene or {}).get("dropped") or []
        return scene if dropped and all(decoration_note(note) for note in dropped) else None

    def _later(self, output):
        """A repair with its untied additions dropped. A repair that gave up drawing, or that still fails, falls back
        on the first scene cleaned the same way."""
        first = self.attempted[0]
        if isinstance(output, dict) and not output.get("draw") and _draws(first):
            return self.check(first, drop_untied=True)
        try:
            return self.check(output, drop_untied=True)
        except ContractError:
            if not (_draws(first) and first is not output):
                raise
            return self.check(first, drop_untied=True)

    def _salvaged(self, error: ContractError):
        """The largest valid part of the last or the first scene, once no further attempt can fix the refusal; None
        when the refusal stands (another attempt may fix it, or nothing can be kept)."""
        details = " ".join(str(detail) for detail in (getattr(error, "details", []) or []))
        if len(self.attempted) < self.attempts and any(marker in details for marker in self.MODEL_FIXABLE):
            return None
        for candidate in (self.attempted[-1], self.attempted[0]):
            if not _draws(candidate):
                continue
            salvaged = self.salvage(candidate)
            if salvaged is not None:
                self.provenance["illustration_salvaged"] = salvaged.get("auto_fixed") or []
                return salvaged
        return None


class HarnessPipeline(StageExecution, OpenStages, BlockRevision, PageTranscription, PageFigures, RunFrame):
    def __init__(self, data_dir, provider, *, router=None, ledger=None, run_store=None,
                 output_dir=None, observer: Callable | None = None, method_check: bool = False,
                 resume_solved: bool = True):
        self.data_dir = Path(data_dir)
        # A run whose solution passed verification but whose explanation sentences did not (the commonest failure
        # of the November 2026 pilot, five or six problems a sheet) leaves its facts and checked paths here; the
        # same request made again starts at the explanation instead of paying for the solving stages twice.
        self.resume_solved = resume_solved
        self._solved: OrderedDict[str, dict] = OrderedDict()
        self._solved_lock = threading.Lock()
        # Off by default until measured: one classify call (plus a repair) per explore attempt labels each step's
        # methods, and a path using a method its audience has not learned is not eligible.
        self.method_check = method_check
        self.call_limit = 14 if method_check else 10
        # A block suggestion must answer inside the 100 s proxy limit (ADR-011), so the revise stage alone gets a
        # shorter deadline than the provider's own; tests shorten it further.
        self.revise_timeout: float = REVISE_TIMEOUT
        self.output_dir = Path(output_dir or self.data_dir.parent / "out" / "harness")
        self.output_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.provider = provider
        self.router = router or ModelRouter()
        self.ledger = ledger
        self.store = run_store or RunStore(self.output_dir / "runs.sqlite3")
        self.observer = observer
        self.catalog = self._load("harness_cases.json", [])
        self.profiles = self._load("teacher_profiles.json", [])
        self.examples = self._load("teacher_examples.json", [])

    def _validate_output(self, stage, output, schema):
        """An explanation recorded before the one-sentence summary existed has no such field; it is read as one that
        left the summary empty, so older recordings still load under the schema that now asks for it."""
        if stage == "narrate" and isinstance(output, dict) and "steps" in output and "title" in output \
                and "summary" not in output:
            output = {**output, "summary": ""}
        super()._validate_output(stage, output, schema)

    def _load(self, name, default):
        path = self.data_dir / name
        return json.loads(path.read_text()) if path.exists() else default

    def _profile(self, request):
        if request.teacher_policy and isinstance(request.teacher_policy, dict):
            version = request.teacher_policy.get("version")
            if version is not None:
                try:
                    return self.store.get_policy_snapshot(request.teacher_id, version)
                except Exception:  # noqa: BLE001, S110 - fall back to current policy on snapshot retrieval failure
                    pass
        profiles = self.profiles.values() if isinstance(self.profiles, dict) else self.profiles
        initial = request.teacher_policy or next((p for p in profiles if p.get("teacher_id") == request.teacher_id), None)
        if initial is None:
            raise ContractError("Teacher profile not registered")
        return self.store.get_policy(request.teacher_id, initial=initial)

    @staticmethod
    def _solved_key(request, source_hash: str, policy: dict) -> str:
        """What a solution is made from, without the run's own key and with the figure named by its content (the
        server writes the same figure to a new temporary path for every run)."""
        direction = dict(request.direction) if isinstance(request.direction, dict) else {}
        image = direction.pop("figure_image", None)
        figure = None
        if isinstance(image, str) and os.path.isfile(image):
            figure = hashlib.sha256(Path(image).read_bytes()).hexdigest()
        return stable_hash({"request": {**asdict(request), "idempotency_key": "", "direction": direction},
                            "figure": figure, "source_hash": source_hash, "policy": policy})

    def _keep_solved(self, key: str | None, facts, explored: Explored, result) -> None:
        if key is None:
            return
        kept = {"facts": copy.deepcopy(facts), "explored": copy.deepcopy(explored), "run_id": result.generation_id,
                "provenance": {name: copy.deepcopy(result.provenance[name]) for name in ("open_mode", "step_methods")
                               if name in result.provenance},
                "pending": [flag for flag in result.human_review_pending
                            if flag in ("catalog_verification_fallback", "method_check_unavailable")]}
        with self._solved_lock:
            self._solved[key] = kept
            self._solved.move_to_end(key)
            while len(self._solved) > SOLVED_KEPT:
                self._solved.popitem(last=False)

    def _take_solved(self, key: str | None) -> dict | None:
        """Used once: a second failed explanation keeps the solution again."""
        if key is None:
            return None
        with self._solved_lock:
            return self._solved.pop(key, None)

    def _input_request(self, request):
        if request.catalog_id is None:
            return request
        cases = self.catalog.values() if isinstance(self.catalog, dict) else self.catalog
        case = next((c for c in cases if c.get("id", c.get("case_id")) == request.catalog_id), None)
        if case is None:
            raise ContractError("Problem not registered in authored input catalog")
        return replace(request, catalog_id=None, text=case.get("question", case.get("text")),
                       problem_family=request.problem_family or case.get("problem_family", request.catalog_id))

    def _check_facts(self, output, ingested):
        facts = ExtractedFacts.from_dict(output)
        # Catalog verifiers read facts by key; open problems may state several conditions of one kind.
        if facts.problem_type in PROBLEM_METHODS and len({f.key for f in facts.facts}) != len(facts.facts):
            raise ContractError("Duplicate facts")
        # The reason tells the kinds apart for the teacher (server.reasons) without quoting the model's words: another
        # problem's fragment or a footer glued to this one, conditions the text layer left unreadable (a fraction
        # flattened to "4 /4", 2026-11-08 pilot), or no problem at all (the extract instruction's own phrase).
        if facts.multiple_problems:
            raise PipelineStop("needs_clarification", "Multiple problems in one source text", "source_ambiguous")
        if any("not a mathematics problem" in unknown.lower() for unknown in facts.unknowns):
            raise PipelineStop("needs_clarification", "Not a mathematics problem", "source_ambiguous")
        if facts.unknowns:
            raise PipelineStop("needs_clarification", f"Unresolved source conditions ({len(facts.unknowns)})", "source_ambiguous")
        checked = []
        for f in facts.facts:
            if f.source.document_hash != ingested.source.document_hash or f.source.page != ingested.source.page or f.source.crop != ingested.source.crop:
                raise ContractError("Fact source does not match selected input")
            quoted = f.evidence
            if f.origin == "explicit_mark" and not ingested.image_path and locate(quoted, ingested.text) is not None:
                # Typed or transcribed text has no page image to carry a mark. What the model calls a mark there is
                # a line of the text (the figure conditions a teacher confirms are appended to it), so it is a text
                # fact and is held to the text rule; 3 first extractions were rejected for the label (2026-11-15).
                f = replace(f, origin="explicit_text")
            if f.origin == "explicit_text":
                f = self._quoted(f, ingested.text)
                # The model's own quote is compared: the stored evidence may be the whole formula around it.
                status, code, reason = check_source_semantics(quoted, f.key, f.value)
                if status == "mismatch":
                    raise PipelineStop("failed", f"Source fact semantic mismatch: {reason}", code or "source_semantic_mismatch")
            if f.origin == "explicit_mark" and (not ingested.image_path or f.source.image_ref != ingested.source.image_ref):
                raise ContractError("Visual fact requires selected-image evidence")
            checked.append(f)
        facts.facts = checked
        facts.facts = [
            replace(f, source=replace(f.source, text_span=[
                ingested.text.index(f.evidence), ingested.text.index(f.evidence) + len(f.evidence)
            ])) if f.origin == "explicit_text" and f.source.text_span is None
            and ingested.text.count(f.evidence) == 1 else f
            for f in facts.facts
        ]
        return facts

    @staticmethod
    def _quoted(fact, text):
        """The fact with its evidence as the source writes it. A verbatim quote is kept; a quote that says the same
        thing in other notation (evidence_match) is replaced by the source's own characters; anything else is not
        in the source and is refused."""
        span = fact.source.text_span
        if fact.evidence in text:
            if span and text[span[0]:span[1]] != fact.evidence:
                raise ContractError("Fact text span does not match evidence")
            return fact
        if span:
            if not same_content(fact.evidence, text[span[0]:span[1]]):
                raise ContractError("Fact text span does not match evidence")
            return replace(fact, evidence=text[span[0]:span[1]])
        found = locate(fact.evidence, text)
        if found is None:
            raise ContractError("Fact evidence is not in selected source text")
        return replace(fact, evidence=text[found[0]:found[1]])

    def _check_paths(self, output, facts, allowed, audience="h1s1"):
        normalize_moves(output)
        paths = read_paths(output)
        reports = []
        eligible = []
        grade_only = set()
        for path in paths:
            checks = verify_path(facts, path)
            if not set(path.moves) <= allowed:
                checks.append(CheckReport(path.id, "domain", "fail", "Method not allowed in this domain"))
            checks.extend(audience_reports(path, audience))
            reports.extend(checks)
            failures = [c for c in checks if c.status == "fail"]
            if not failures:
                path.verified = bool(checks) and all(c.status == "pass" for c in checks)
                eligible.append(path)
            elif all(c.kind in GRADE_KINDS for c in failures):
                grade_only.add(path.id)
        return paths, eligible, reports, grade_only

    def _method_reports(self, request, run_id, runtime, problem_text, paths, audience) -> list[CheckReport]:
        """Audience failures for steps whose classified methods come after the audience. Runs inside the explore
        check, so the explore call's bookkeeping in runtime is put back afterwards. If classification itself fails
        the paths go on unchecked and the run says so."""
        if not self.method_check or not paths:
            return []
        saved = {key: runtime.get(key) for key in ("spec", "response", "reservation")}
        try:
            labels = self._quality_call(request, run_id, "classify", classify_context(problem_text, paths),
                                        CLASSIFY_SCHEMA, runtime, lambda output: check_classification(output, paths))
        except PipelineStop:
            if "method_check_unavailable" not in runtime["result"].human_review_pending:
                runtime["result"].human_review_pending.append("method_check_unavailable")
            return []
        finally:
            runtime.update(saved)
        runtime["result"].provenance.setdefault("step_methods", {}).update(
            {f"{path_id}/{step_id}": methods for (path_id, step_id), methods in labels.items()})
        return method_reports(labels, audience)

    def _explore_and_verify(self, request, run_id, runtime, explore_context, facts, problem_text, allowed, audience,
                            result) -> Explored:
        """One verifier interface over both paths. A catalog problem type (math-v1) is solved and checked against
        its registered methods; every other problem, or a catalog problem whose call failed, takes the open
        curriculum path: CAS step checks plus an independent solution, with a verification level per path."""
        if facts.problem_type in PROBLEM_METHODS:
            def catalog_check(output):
                paths, eligible, checks, grade_only = self._check_paths(output, facts, allowed, audience)
                failed = self._method_reports(request, run_id, runtime, problem_text, eligible, audience)
                eligible = still_eligible(eligible, checks, grade_only, failed,
                                          "All generated paths failed mathematical or domain checks")
                return paths, eligible, checks
            try:
                # One try: a format slip here would otherwise cost a repair before the open path (ADR-008)
                paths, eligible, reports = self._quality_call(request, run_id, "explore", explore_context,
                                                             EXPLORE_SCHEMA, runtime, catalog_check, attempts=1)
                return Explored(paths, eligible, reports, None, open_mode=False)
            except PipelineStop as stop:
                # A catalog type solved above the audience may still have an in-range open solution
                if stop.code not in ("provider_failure", "above_audience"):
                    raise
                result.human_review_pending.append("catalog_verification_fallback")
        paths, eligible, reports, levels = self._open_explore(
            request, run_id, runtime, explore_context, facts, problem_text, audience=audience)
        result.provenance["open_mode"] = True
        return Explored(paths, eligible, reports, levels, open_mode=True)

    def _illustrate(self, request, run_id, runtime, selected, facts, problem_text, steps, result) -> dict | None:
        """One explanation drawing (F8), checked against its own coordinates; the explanation stands without it, so
        a drawing that still fails after one repair, or no room left in the run's calls, only leaves it out."""
        direction = request.direction if isinstance(request.direction, dict) else {}
        # The form sets the stage cap (scene.STAGE_CAPS: a lesson walks through five, the standard page two)
        check, salvage = _scene_checks(
            selected, facts, problem_text, steps, frame=direction.get("frame", "standard"),
            max_frames=2 if result.provenance.get("profile", {}).get("explain_depth") == "short" else 5)
        image = direction.get("figure_image")
        # A graph of the problem's own functions needs no model: drawn from them when it passes the same checks
        graph = _graph_scene(selected, facts, problem_text, has_image=bool(image))
        if graph is not None:
            try:
                scene = check(graph)
            except ContractError:
                scene = None
            if scene:
                result.provenance["illustration_source"] = "graph"
                _note_scene(result.provenance, scene, selected)
                return scene
        if runtime["calls"] >= getattr(self, "call_limit", 10) - 1:
            result.provenance["illustration"] = "skipped_call_limit"
            return None
        context = _scene_context(selected, facts, problem_text, steps, with_figure=bool(image))
        attempts = 2
        try:
            scene = self._quality_call(request, run_id, "illustrate", context, SCENE_SCHEMA, runtime,
                                       _SceneAttempts(check, salvage, result.provenance, attempts), attempts=attempts,
                                       image=image if isinstance(image, str) and os.path.isfile(image) else None)
        except PipelineStop as stop:
            result.provenance["illustration"] = stop.code or stop.state
            return None
        if scene and image and not adds_to_figure(scene, problem_text):
            # the problem's own figure is printed beside the explanation; a drawing that adds nothing a step uses
            # only repeats it (2022 CSAT review)
            result.provenance["illustration"] = "repeats_problem_figure"
            return None
        _note_scene(result.provenance, scene, selected)
        return scene

    def generate(self, request: GenerationRequest) -> GenerationResult:
        start_time = monotonic()
        result, runtime = self._open_run(request)
        run = _Run(request, result, runtime, stable_hash(asdict(request)))
        try:
            cached = self._admit(run)
            if cached is not None:
                return cached
            self._read_facts(run)
            self._profile_problem(run)
            self._compile(run)
            self._solve(run)
            self._select(run)
            self._plan(run)
            self._narrate(run)
            self._draw(run)
            self._release(run)
        except PipelineStop as e:
            result.state, result.reason = e.state, e.reason
            result.failure_code = e.code or ("source_ambiguous" if e.state == "needs_clarification" else "provider_failure")
        except IngestionError as e:
            result.state, result.reason = "failed", e.code
            result.failure_code = "source_invalid"
        except StoreConflictError as e:
            result.state, result.reason, result.failure_code = "failed", str(e), "revision_conflict"
        except (ContractError, StoreValidationError, KeyError, ValueError, TypeError) as e:
            result.state, result.reason = "failed", str(e)
            # Only a refused reading is the text's: a KeyError or TypeError is a fault in our code or a malformed model
            # answer, and telling the teacher to fix the text sends them comparing a correct page (QA 2026-11-24)
            read = isinstance(e, (ContractError, StoreValidationError)) or type(e) is ValueError
            result.failure_code = ("source_invalid" if run.stage in {"pipeline", "extract"} and read
                                   else "provider_failure")
        except ImportError:
            result.state, result.reason = "failed", "dependency_missing"
            result.failure_code = "provider_failure"
        self._finish(run, start_time)
        return result

    def _admit(self, run: _Run) -> GenerationResult | None:
        """Checks the request, reads its source and reserves the run. Returns the stored result when the same
        request was made before, None when this run is to be made."""
        request, result = run.request, run.result
        request.validate()
        if request.domain_id not in DOMAIN_METHODS:
            raise ContractError("Unsupported domain")
        self._check_provider_mode(request, replay=True)
        run.policy = policy = self._profile(request)
        result.policy_version = policy["version"]
        input_request = self._input_request(request)
        run.ingested = ingested = ingest(input_request, self.output_dir / "sources")
        run.request_hash = stable_hash({"request": {**asdict(request), "idempotency_key": ""},
                                        "source_hash": ingested.source.document_hash, "policy": policy})
        key = request.idempotency_key or run.request_hash
        run.solved_key = self._solved_key(request, ingested.source.document_hash, policy) if self.resume_solved else None
        run.request = request = replace(request, idempotency_key=key)
        cached = self.store.find_request(request.teacher_id, key, run.request_hash)
        if cached:
            if cached.get("result"):
                return cached["result"]
            raise PipelineStop("needs_review", "Prior execution is incomplete; automatic redispatch blocked")
        envelope = self.store.begin_run(run.run_id, request.teacher_id, result.policy_version, run.request_hash, key)
        if not envelope.get("created", True):
            if envelope.get("result"):
                return envelope["result"]
            raise PipelineStop("needs_review", "Concurrent execution already reserved this request")
        run.started = True
        result.source = {**asdict(ingested.source), "image_path": ingested.image_path,
                         "input_kind": ingested.input_kind, "transform": ingested.transform}
        return None

    def _read_facts(self, run: _Run) -> None:
        """The problem's facts: extracted, or taken from a run of the same request whose explanation failed."""
        request, result, ingested = run.request, run.result, run.ingested
        run.case_id = request.catalog_id or request.problem_family
        extraction = {"case_id": run.case_id, "problem_text": ingested.text,
                      "source": asdict(ingested.source), "direction": extraction_direction(request.direction),
                      "audience_guide": audience_unit_guide(),
                      "audience_rule": "Set audience to the earliest semester (a 2015-curriculum course such as 수학Ⅱ counts as the semester audience_guide lists it under) whose units cover the problem's core content (what the question asks the student to do), using audience_guide. Ignore any requested audience."}
        # The problem's figure goes with the reading, as it goes with the independent answer (open_stages): until
        # 2026-12-13 the input named the server's temporary file (direction.figure_image), which no agent can open,
        # and no image was attached. A source that is itself an image stays the one image of the call.
        figure = request.direction.get("figure_image") if isinstance(request.direction, dict) else None
        image = ingested.image_path
        if not image and isinstance(figure, str) and os.path.isfile(figure):
            image = figure
            extraction["figure"] = EXTRACT_FIGURE
        run.stage = "extract"
        run.solved = solved = self._take_solved(run.solved_key)
        if solved is not None:
            facts = solved["facts"]
            result.provenance.update(solved["provenance"])
            result.provenance["resumed_from"] = solved["run_id"]
            result.human_review_pending.extend(solved["pending"])
        else:
            facts = self._quality_call(request, run.run_id, "extract", extraction, FACTS_SCHEMA, run.runtime,
                                       lambda o: self._check_facts(o, ingested), image=image)
        run.facts = facts
        result.extracted = asdict(facts)

    def _profile_problem(self, run: _Run) -> None:
        """Who the explanation is for and how much solving effort the problem's look calls for."""
        request, result, facts = run.request, run.result, run.facts
        # The facts are read: an error from here on is ours, not the problem text's. A profile error was reported
        # as "문항 글을 제대로 읽지 못했어요" while the text rendered fine (QA 2026-11-24, 수능 20번). Profiling is
        # recorded under compile, the stage it prepares (stage_records.STAGES has no stage of its own for it).
        run.stage = "compile"
        run.target = target = resolve_audience(request.direction, facts)
        result.provenance["audience"] = target
        # ADR-006 amendment 3: the problem's own semester (clamped into the audience) is explained in full, so a
        # 수능 paper does not fold a 수학Ⅰ problem as learned long ago; the ceiling stays the audience's grade.
        run.audience = audience = focus_audience(target, facts.audience)
        result.provenance["audience_focus"] = audience
        # The extract estimate is kept for diagnosis only: it can be wrong either way (a MiniMax run put a first-grade
        # linear equation in m2s1, 2026-10-21), so out-of-audience is judged from the solution (ADR-006 amendment 2)
        result.provenance["extracted_audience"] = facts.audience
        # ADR-008: the problem's look decides the solving effort; the teacher's choice overrides it
        run.requested = requested = requested_depth(request.direction)
        run.pre = pre = first_profile(facts, run.ingested.text, audience)
        run.solve_plan = plan = solve_plan(requested or pre["depth"])
        run.runtime["efforts"] = {"explore": plan["effort"], "crosscheck": plan["effort"]}
        if run.runtime.get("escalate"):
            # The second try of an unverified problem solves at xhigh at least: Sonnet thinks only from xhigh, and the
            # independent answer moves to Sonnet there (stage_execution.ESCALATED_STAGES)
            run.runtime["efforts"] = {stage: at_least_xhigh(effort) for stage, effort in run.runtime["efforts"].items()}
            result.provenance["escalated"] = True
        result.provenance["profile"] = {"pre": pre, "requested": requested,
                                        "solve_depth": requested or pre["depth"], "solve_plan": plan}

    def _compile(self, run: _Run) -> None:
        """The teacher's policy for this problem, refused when its hard constraints cannot hold together."""
        request, result, facts, policy = run.request, run.result, run.facts, run.policy
        self._event(run.run_id, "compile", "before_stage", policy_version=policy["version"])
        run.stage = "compile"
        stage_start = monotonic()
        try:
            compiled = compile_policy(request, facts, policy, self.examples)
        except ContractError as err:
            if "conflict" in str(err).lower():
                raise PipelineStop("needs_clarification", str(err), "contradictory_constraints")
            raise
        allowed = DOMAIN_METHODS[request.domain_id]
        if not set(compiled["must_use"]) <= allowed:
            raise PipelineStop("unsupported", "Teacher method constraint is outside domain", "unsupported_method")
        if set(compiled["must_use"]) & set(compiled["must_not_use"]):
            raise PipelineStop("needs_clarification", "Teacher hard constraints conflict", "contradictory_constraints")
        if not set(compiled["must_not_use"]) <= METHODS:
            raise PipelineStop("needs_clarification", "Unknown forbidden method", "unknown_forbidden_method")
        self._event(run.run_id, "compile", "after_stage", output_hash=stable_hash(compiled))
        self._record(result, "compile", stable_hash({"facts": asdict(facts), "policy": policy}),
                     stable_hash(compiled), (monotonic() - stage_start) * 1000, artifact_data=compiled)
        run.compiled, run.allowed = compiled, allowed

    def _explore_context(self, run: _Run) -> dict:
        """What the explore call is given; a graph-choice problem's task is read here."""
        request, facts, compiled, audience = run.request, run.facts, run.compiled, run.audience
        explore_context = {"case_id": run.case_id, "problem_text": run.ingested.text, "facts": asdict(facts),
                           "pedagogy": prompt_policy(compiled, request.variant), "domain_id": request.domain_id,
                           "allowed_methods": sorted(run.allowed), "must_use": compiled["must_use"],
                           "must_not_use": compiled["must_not_use"],
                           "audience_id": audience, "path_budget": path_budget(run.solve_plan, compiled),
                           **explore_audience_context(audience)}
        if request.direction.get("graph_choice") is not None:
            try:
                run.graph_choice = graph_choice = read_graph_choice(request.direction["graph_choice"])
            except ValueError as error:
                raise PipelineStop("needs_clarification", str(error), "source_invalid") from error
            explore_context["graph_choice_task"] = GRAPH_CHOICE_TASK.format(
                var=graph_choice["var"], start=graph_choice["from"], end=graph_choice["to"])
        return explore_context

    def _solve(self, run: _Run) -> None:
        """Solution paths and their checks: explored and verified, or the ones kept from the earlier run."""
        request, result, facts, solved = run.request, run.result, run.facts, run.solved
        explore_context = self._explore_context(run)
        run.stage = "explore"
        stage_start = monotonic()
        run.explored = explored = solved["explored"] if solved is not None else self._explore_and_verify(
            request, run.run_id, run.runtime, explore_context, facts, run.ingested.text, run.allowed, run.audience,
            result)
        # Selection and the explanation work on the paths; a copy stays for a retry of the explanation alone.
        run.kept = copy.deepcopy(explored) if run.solved_key is not None else None
        if explored.open_mode:
            run.allowed = frozenset(m for p in explored.eligible for m in p.moves)
            run.compiled = {**run.compiled, "must_use": []}
        self._record_verification(run, stage_start)

    def _record_verification(self, run: _Run, stage_start: float) -> None:
        result, explored = run.result, run.explored
        result.candidates = [asdict(p) for p in explored.paths]
        result.checks = [asdict(c) for c in explored.reports]
        self._event(run.run_id, "verify", "after_stage", output_hash=stable_hash(result.checks))
        unsupported = any(c.status == "unsupported" for c in explored.reports)
        self._record(result, "verify", stable_hash({"facts": asdict(run.facts), "paths": result.candidates}),
                     stable_hash(result.checks), (monotonic() - stage_start) * 1000,
                     status="unsupported" if unsupported else "completed",
                     failure_code="unsupported_verification" if unsupported else None, artifact_data=result.checks)

    def _select(self, run: _Run) -> None:
        """The path the explanation is written from, among those that satisfy the teacher's constraints."""
        result, eligible, audience = run.result, run.explored.eligible, run.audience
        step_methods = result.provenance.get("step_methods")
        selected, scores = select_path(eligible, run.compiled, run.allowed,
                                       lambda p: standardness(p, audience, step_methods))
        if selected is None:
            raise PipelineStop("needs_clarification", "No path satisfies all teacher constraints")
        if run.graph_choice is not None:
            # The answer is the choice whose teacher-confirmed shape equals the solved function's computed shape.
            chosen = resolve_graph_choice(run.graph_choice, selected.final_answer)
            if chosen is None:
                raise PipelineStop("needs_review", "The solved function's graph matches no single choice",
                                   "unsupported_verification")
            result.provenance["graph_choice"] = chosen
        run.selected, run.scores = selected, scores

    def _plan(self, run: _Run) -> None:
        """How deep and in which blocks the selected path is explained; the path is locked from here on."""
        request, result, selected, eligible = run.request, run.result, run.selected, run.explored.eligible
        post, depth = explanation_depth(selected, eligible, run.pre, run.ingested.text, run.requested)
        result.provenance["profile"].update({"post": post, "explain_depth": depth})
        run.locked = stable_hash(asdict(selected))
        result.selected_path = asdict(selected)
        run.explanation = explanation = plan_explanation(
            selected, eligible, run.pre, run.audience, run.ingested.text, request.direction.get("frame", "standard"),
            depth)
        if run.compiled.get("style_rules"):
            # The teacher's approved style rules travel in the plan: the narrate prompt names them and the check
            # holds the explanation to them (ADR-016 A)
            explanation.plan["style"] = run.compiled["style_rules"]
        result.provenance["step_density"] = explanation.densities
        result.provenance["profile"]["explanation_plan"] = explanation.plan

    def _narrate_context(self, run: _Run) -> dict:
        request, selected = run.request, run.selected
        frame, densities, alternative, plan = run.explanation
        return {"case_id": run.case_id, "selected_path": asdict(selected),
                "problem_text": run.ingested.text, "pedagogy": prompt_policy(run.compiled, request.variant),
                "frame": frame, "frame_instructions": frame_instructions(frame),
                "audience": label_of_audience(run.target),
                # A formula the page cannot print is marked, so its prose says what the step finds
                "step_density": [{"source_step_id": s.id, "density": densities[s.id],
                                  **({} if formula_shown(s.math) else {"formula_shown": False})}
                                 for s in selected.steps],
                "density_instructions": density_instructions(densities),
                "explanation_plan": {k: v for k, v in plan.items() if k != "hard"},
                "plan_instructions": plan_instructions(plan),
                **({"alternative_path": asdict(alternative)} if alternative else {})}

    def _narrate(self, run: _Run) -> None:
        """The explanation's sentences. When they are refused to the end the verified solution is kept for the next
        try of the same request, and the run goes on with empty sentences for the teacher to see."""
        request, result, selected = run.request, run.result, run.selected
        frame, densities, alternative, plan = run.explanation
        narrate_context = self._narrate_context(run)
        run.stage = "narrate"
        # A third try beats the title-only fallback (register slips twice in a row, 2026-10-20), and the geometry
        # review (2026-10-30) found runs giving up after three notation rejections with two calls of the ten-call
        # budget unspent. One more repair is spent only while the run's call budget can hold it; _invoke still
        # enforces the limit, so this never turns a narration rejection into a budget failure.
        attempts = 4 if self.call_limit - run.runtime["calls"] >= 4 else 3
        try:
            result.narration, result.document = self._quality_call(
                request, run.run_id, "narrate", narrate_context, NARRATE_DOC_SCHEMA, run.runtime,
                lambda output: narration_check(output, selected, run.ingested.text, frame, densities, plan,
                                               alternative),
                attempts=attempts)
        except PipelineStop as e:
            if run.kept is not None and e.failure_code != "budget_blocked":
                self._keep_solved(run.solved_key, run.facts, run.kept, result)
            if e.failure_code == "narration_invalid":
                result.narration = [{"source_step_id": s.id, "heading": "", "explanation": ""} for s in selected.steps]
                result.document = {"title": "", "frame": frame, "concept": "", "mistakes": [], "check": "", "teacher_points": ""}
                result.provenance["narration_fallback"] = True
                result.human_review_pending.append("narration_fallback")
            else:
                raise

    def _draw(self, run: _Run) -> None:
        """The explanation's drawing, when the problem wants one and the explanation has its sentences."""
        request, result, selected = run.request, run.result, run.selected
        drawing = wants_drawing(run.ingested.text, request.direction) and run.graph_choice is None
        if drawing and result.provenance.get("narration_fallback"):
            # A draft without its sentences is not released (the server refuses it as narration_failed), so a
            # drawing for it would be paid for and thrown away. The verified solution is kept above; the same
            # request made again starts at the explanation and draws once that explanation passes.
            result.provenance["illustration"] = "skipped_narration_fallback"
        elif drawing:
            steps_text = [f"{step.claim} {step.math}" for step in selected.steps]
            steps_text += [f"{row.get('heading', '')} {row.get('explanation', '')}"
                           for row in (result.narration or [])]
            result.illustration = self._illustrate(request, run.run_id, run.runtime, selected, run.facts,
                                                   run.ingested.text, steps_text, result)

    def _release(self, run: _Run) -> None:
        """Draft or review: the selected path's level, lowered when the source's conditions are not confirmed."""
        request, result, selected, facts = run.request, run.result, run.selected, run.facts
        levels, compiled = run.explored.levels, run.compiled
        if stable_hash(asdict(selected)) != run.locked:
            raise PipelineStop("failed", "Selected mathematical path was modified")
        source_confirmed = run.ingested.input_kind == "text" or request.confirmed_facts_hash == stable_hash(asdict(facts))
        if not source_confirmed:
            selected.verified = False
            result.selected_path["verified"] = False
            result.human_review_pending.append("source_conditions")
        if guessed_source(facts):
            # A condition the reader could not quote (a misprint read as meant) no longer withholds a checked
            # solution: it is released with the reading on it, for the teacher to confirm before approval (user
            # decision 2026-11-25; server.solution_builder.source_review). The solution's own checks still decide.
            result.human_review_pending.append("derived_source_conditions")
        unused = unused_conditions(facts, selected)
        if unused:
            # Still uncited after the explore stage's one re-read: released, but the teacher compares the reading
            # with the original before approving (server.solution_builder.source_review)
            result.human_review_pending.append("unused_source_conditions")
            result.provenance["unused_conditions"] = [fact.id for fact in unused]
        level = levels[selected.id] if levels is not None else "verified" if selected.verified else "needs_review"
        result.provenance["verification_level"] = release_level(level, source_confirmed)
        result.state = release_state(result.provenance["verification_level"])
        result.provenance.update({"scores": run.scores, "compiled_policy": compiled,
                                  "effective_policy": compiled,
                                  "facts_confirmation_hash": stable_hash(asdict(facts))})

    def _finish(self, run: _Run, start_time: float) -> None:
        """What every generation ends with, passed or failed: its accounting, and for a run the store holds, the
        records that close it."""
        request, result, runtime = run.request, run.result, run.runtime
        result.provenance.update({"mode": request.mode, "variant": request.variant, "schema_version": SCHEMA_VERSION,
                                  "prompt_version": PROMPT_VERSION, "provider_results": runtime["provider_results"],
                                  "calls": runtime["calls"], "quality_repair_used": runtime["repair_used"],
                                  "policy_version": result.policy_version, "teacher_approved": False})
        result.cost = self._run_cost(request, run.run_id)
        if not run.started:
            return
        if result.failure_code and run.stage != "pipeline" and result.stage_records[-1]["stage"] != run.stage:
            self._record(result, run.stage, run.request_hash, None, (monotonic() - start_time) * 1000,
                         status=LEGACY_STATES[result.state], terminal_state=result.state, failure_code=result.failure_code)
        pipeline_data = {"selected_path": result.selected_path, "narration": result.narration,
                         "document": result.document} if result.selected_path else None
        self._close_run(result, run.request_hash, stable_hash(pipeline_data) if pipeline_data else None, start_time,
                        LEGACY_STATES[result.state], artifact_data=pipeline_data)
        self._event(run.run_id, "pipeline", "after_stage" if result.state in ("draft_ready", "needs_review") else "on_error", state=result.state, code=result.failure_code)
        self.store.save_result(result)
