"""Generation through the engine: the teacher's agent by default, an API key under a monthly cap otherwise."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from anthropic_provider import AnthropicMessagesProvider
from contracts import GenerationRequest
from curriculum_levels import AUDIENCES
from ledger import BudgetLedger
from PIL import Image
from providers import OpenAIResponsesProvider, Provider
from routing import ModelRouter
from stage_contract_adapter import PROMPT_VERSION
from store import RunStore

from server.config import Config
from server.doc_blocks import solution_document
from server.latex_input import latex_to_open
from server.models import (
    APIError,
    BlockProposal,
    Capabilities,
    Check,
    DocBlock,
    Problem,
    Solution,
    TableBlock,
    User,
    Worksheet,
)
from server.presentation import checked_label as checked_label  # noqa: PLC0414 - explicit re-export
from server.presentation import korean_or as _korean_or  # noqa: F401 - the name tests import
from server.presentation import narration_markup
from server.reasons import agent_stop, engine_failure, failure_error
from server.solution_builder import build_solution, check_list
from server.solution_builder import figure_blocks as _figures  # noqa: F401 - the name tests import
from server.solution_builder import scene_figure_blocks as scene_figure_blocks  # noqa: PLC0414 - explicit re-export

DOMAIN_ID = "kr-middle-high1-v1"

FIGURE_FACTS_HEADING = "[그림에서 읽은 조건]"
TABLE_HEADING = "[표]"
FIGURE_CHOICES_HEADING = "[그림 선지]"


def pipeline_text(problem: Problem) -> str:
    """The problem text the pipeline solves: the problem's tables (part of the confirmed text, F6) and the figure
    facts are appended as conditions. Facts not yet confirmed are used too (the draft is then marked and cannot be
    approved until they are), so a figure problem gets a draft the teacher can check instead of nothing."""
    text = problem.text
    for block in problem.blocks:
        if isinstance(block, TableBlock):
            rows = "\n".join("| " + " | ".join(cell or " " for cell in row) + " |" for row in block.rows)
            text = f"{text}\n\n{TABLE_HEADING}\n{rows}"
    text = _with_figure_choices(text, problem)
    if not (problem.needsFigure and problem.figureFacts):
        return text
    facts = "\n".join("- " + fact for fact in problem.figureFacts)
    return f"{text}\n\n{FIGURE_FACTS_HEADING}\n{facts}"


def _with_figure_choices(text: str, problem: Problem) -> str:
    """A choice that is a figure is a caption on its asset, not text, so the solvers saw no ①~⑤ at all and the
    reading was refused as missing conditions (QA 2026-11-24). The text names the choices and where each is in the
    attached image, which stacks the problem's cropped figures top to bottom in asset order (_figure_png_for)."""
    captions = problem.figureCaptions
    if not captions:
        return text
    order = [captions.get(asset.id) or "문항 그림" for asset in problem.assets
             if asset.source is not None and asset.source.crop]
    choices = [caption for caption in order if caption != "문항 그림"]
    if not choices:
        return text
    return (f"{text}\n\n{FIGURE_CHOICES_HEADING}\n선지 {', '.join(choices)}는 그림이다. 첨부한 그림은 위에서부터 "
            f"차례로 {', '.join(order)}이다. 답은 고른 선지의 번호로 쓴다.")


def compose_figure_png(crops: list[bytes]) -> bytes | None:
    """Stack cropped figure images vertically with 8 px white gaps."""
    if not crops:
        return None
    images: list[Image.Image] = []
    for crop_bytes in crops:
        with Image.open(io.BytesIO(crop_bytes)) as img:
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                bg = Image.new("RGB", img.size, (255, 255, 255))
                bg.paste(img, mask=img.convert("RGBA").split()[3])
                images.append(bg)
            else:
                images.append(img.convert("RGB"))

    max_width = max(img.width for img in images)
    total_height = sum(img.height for img in images) + 8 * (len(images) - 1)

    stacked = Image.new("RGB", (max_width, total_height), (255, 255, 255))
    y = 0
    for img in images:
        stacked.paste(img, (0, y))
        y += img.height + 8

    output = io.BytesIO()
    stacked.save(output, format="PNG")
    return output.getvalue()


@dataclass(frozen=True, slots=True)
class GenerationInput:
    problem: Problem
    key: str
    frame: Literal["standard", "lesson", "mistakes"]
    audience: str = "auto"
    policy_version: int = 1
    policy_hash: str | None = None
    policy_snapshot: dict[str, object] | None = None
    figure_png: bytes | None = None
    # The job's second try of a problem that was left unverified or misread: the engine starts its reading and
    # independent answer on the stronger route and solves at xhigh (jobs.ESCALATED)
    escalate: bool = False


class Generator(Protocol):
    def generate(self, user: User, request: GenerationInput) -> Solution: ...


def capabilities(config: Config, injected: bool = False) -> Capabilities:
    required = ("jsonschema", "sympy", "pydantic")
    dependencies = all(importlib.util.find_spec(name) is not None for name in required)
    # An agent connects after the server starts (its presence is the agent status, not a capability); an API
    # needs its key in the environment.
    key_env = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}.get(config.provider)
    available = key_env is None or bool(os.environ.get(key_env, "").strip())
    generation = injected or (available and dependencies)
    reasons = []
    if not generation:
        if not available:
            reasons.append(f"{key_env} 환경 변수에 API 키를 넣어 주세요.")
        if not dependencies:
            reasons.append("생성 엔진 설치를 확인해 주세요.")
    reasons.append("문항 인식 결과를 원문과 비교해 주세요. 이미지·스캔 쪽은 숫자와 수식을 특히 꼼꼼히 봐 주세요.")
    return Capabilities(generation=generation, extraction=True, reason=" ".join(reasons))


def _is_releasable_proof(result) -> bool:
    """A proof cannot be verified automatically; it is released with a step checklist the teacher must confirm
    before approval (2026-10-19 decision). Only a proof with no failing check and no guessed condition qualifies."""
    path = result.selected_path
    return (path is not None and str(path.get("final_answer", "")).strip().lower() == "proof"
            and not any(c.get("status") == "fail" for c in result.checks)
            and "derived_source_conditions" not in (result.human_review_pending or []))


def _refuse_unreleasable(result, is_proof: bool) -> None:
    """Anything unverified other than a qualifying proof stays unreleased (ADR-005 amendment). Every refusal is an
    APIError whose code names the kind of failure (server.reasons) and whose message tells the teacher what to do."""
    path = result.selected_path
    if result.state == "needs_review" and path is not None and not is_proof:
        raise failure_error("unverified_solution")
    if getattr(result, "failure_code", None) == "above_audience":
        labels = {a["id"]: a["label"] for a in AUDIENCES}
        audience = result.provenance.get("audience")
        chosen = labels.get(audience, audience)
        # every solution found needed a method the audience has not learned (ADR-006 amendment 2)
        message = f"이 문항은 선택한 해설 대상({chosen})이 아직 배우지 않은 방법이 있어야 풀 수 있어요."
        raise failure_error("above_audience", message + " 해설 대상을 바꿔 주세요.")
    if result.state not in ("draft_ready", "needs_review") or path is None:
        raise engine_failure(result)
    if (result.provenance or {}).get("narration_fallback"):
        # The paths passed the CAS checks, but a student document of headings like "1단계" over bare equations is not
        # an explanation (geometry review 2026-10-30). It stays out of the release like every other no-draft reason;
        # the teacher writes the sentences, as with any problem the model left without a draft.
        raise failure_error("narration_failed")


# The stages one problem's explanation may call (the page read and a block revision have their own).
PROBLEM_STAGES = ("extract", "explore", "crosscheck", "narrate", "classify", "illustrate")
PAGE_STAGES = ("transcribe", "locate")
REVISE_STAGES = ("revise",)


def _configured_provider(config: Config, provider: Provider | None) -> Provider:
    """The provider given (the agent broker's, or a test's), else the API the configuration names."""
    if provider is None:
        provider = AnthropicMessagesProvider() if config.provider == "anthropic" else OpenAIResponsesProvider()
    return provider


class LiveHarness:
    mode: Literal["live", "dev"] = "live"

    def __init__(self, config: Config, provider: Provider | None = None):
        from pipeline import HarnessPipeline  # the whole engine (about 0.2 s): loaded when a harness is built
        self.config = config
        self.store = RunStore(config.data_path / "runs.sqlite3")
        provider = _configured_provider(config, provider)
        router = ModelRouter(config.model_profile)
        # An agent's answers run in the engine's "dev" mode: the same stages and validators, no price ledger.
        self.mode = "dev" if getattr(provider, "is_dev", False) else "live"
        self.pipeline = HarnessPipeline(
            config.data_path / "inputs", provider, router=router,
            ledger=BudgetLedger(config.data_path / "budget.sqlite3", config.api_monthly_micro_usd, period="month"),
            run_store=self.store, output_dir=config.data_path / "harness", method_check=config.method_check,
        )

    @property
    def cache_identity(self) -> str:
        """Which generator made an explanation, for reuse: a dev model's output is never served as a live one."""
        provider = self.pipeline.provider
        parts = [self.mode, getattr(provider, "PROVENANCE", type(provider).__name__), getattr(provider, "model", ""),
                 getattr(self.pipeline.router, "profile", ""), PROMPT_VERSION]
        if getattr(self.pipeline, "method_check", False):
            parts.append("method-check")
        if getattr(self.pipeline.router, "overrides", None):  # a measured route must not serve the profile's explanations
            parts.append(json.dumps(self.pipeline.router.overrides, sort_keys=True))
        return ":".join(str(part) for part in parts)

    def get_policy(self, user: User) -> dict:
        return self.store.get_policy(user.id)

    def _policy_or_initial(self, user: User) -> dict:
        """The teacher's stored policy; a teacher without one yet falls back to the initial version, as jobs do."""
        try:
            return self.get_policy(user)
        except (KeyError, ValueError):
            return {"teacher_id": user.id, "version": 1}

    def generate(self, user: User, request: GenerationInput) -> Solution:
        problem = request.problem
        direction = self._direction(request)
        temp_path: Path | None = None
        try:
            if request.figure_png is not None:
                tmp_dir = self.config.data_path / "tmp"
                tmp_dir.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=tmp_dir, suffix=".png", delete=False) as tf:
                    tf.write(request.figure_png)
                    temp_path = Path(tf.name)
                direction["figure_image"] = str(temp_path.resolve())
            result = self.pipeline.generate(GenerationRequest(
                teacher_id=user.id, domain_id=DOMAIN_ID, text=pipeline_text(problem), direction=direction,
                teacher_policy=request.policy_snapshot or {"teacher_id": user.id, "version": request.policy_version},
                mode=self.mode, idempotency_key=request.key,
            ))
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
        path = result.selected_path
        is_proof = _is_releasable_proof(result)
        _refuse_unreleasable(result, is_proof)
        checks = self._checks(result, path, is_proof)
        return self._solution(request, result, path, checks, is_proof)

    @staticmethod
    def _direction(request: GenerationInput) -> dict:
        """What the teacher asked for: frame, memo, audience and, once confirmed, the graph-choice shapes. Granularity
        and emphasis are the teacher's style (compile_policy reads the policy when the direction is silent); only
        the lesson frame forces fine steps and the mistakes frame adds its emphasis (ADR-012)."""
        problem = request.problem
        direction: dict = {
            "free_text": f"{problem.memo}\nWorksheet frame: {request.frame}",
            "frame": request.frame,
        }
        if request.frame == "lesson":
            direction["granularity"] = "fine"
        if request.frame == "mistakes":
            policy_emphasis = list((request.policy_snapshot or {}).get("emphasis") or [])
            direction["emphasis"] = policy_emphasis + ["common_mistakes"]
        if request.audience != "auto":
            direction["audience"] = request.audience
        if problem.depth != "auto":
            direction["depth"] = problem.depth
        if problem.needsFigure and problem.graphChoice is not None:
            direction["graph_choice"] = problem.graphChoice.engine_spec()
        if request.escalate:
            direction["escalate"] = True
        return direction

    @staticmethod
    def _checks(result, path: dict, is_proof: bool) -> list[Check]:
        """The teacher-facing check list: engine reports for the selected path plus the release notes."""
        return check_list(result, path, is_proof)

    @staticmethod
    def _solution(request: GenerationInput, result, path: dict, checks: list[Check], is_proof: bool) -> Solution:
        """The engine result as the teacher's editable document (server.solution_builder)."""
        return build_solution(request.problem, request.frame, request.policy_version, pipeline_text(request.problem),
                              result, path, checks, is_proof)

    def revise(self, user: User, worksheet: Worksheet, problem: Problem, block: DocBlock, instruction: str) -> BlockProposal:

        def to_open(text: str | None) -> str:
            if not text:
                return ""
            return re.sub(r"\$([^$]+)\$", lambda m: f"${latex_to_open(m.group(1)) or m.group(1)}$", text)

        heading_open = to_open(block.heading) if block.heading else ""
        body_open = to_open(block.body)
        block_dict = {
            "kind": block.kind,
            "heading": heading_open,
            "body": body_open,
            "math": (latex_to_open(block.latex) or "") if block.latex else "",
        }
        solution_blocks = (problem.solution.document if problem.solution and problem.solution.document
                           else (solution_document(problem.solution) if problem.solution else []))
        steps = [{"heading": b.heading or "", "math": (latex_to_open(b.latex) or "") if b.latex else ""}
                 for b in solution_blocks if b.kind == "step"]
        policy = self._policy_or_initial(user)
        revision = {
            "case_id": problem.id,
            "problem_text": problem.text,
            "frame": worksheet.frame,
            "block": block_dict,
            "steps": steps,
            "instruction": instruction,
        }
        res = self.pipeline.revise_block(
            GenerationRequest(
                teacher_id=user.id,
                domain_id=DOMAIN_ID,
                text=problem.text,
                teacher_policy=policy,
                mode=self.mode,
            ),
            revision,
        )
        if res.get("failure_code") == "budget_blocked":
            raise failure_error("budget_blocked")
        if res.get("failure_code") == "timeout":
            raise APIError(504, "revision_timeout", "AI 수정 제안이 오래 걸려 멈추었어요. 잠시 후 다시 시도해 주세요.")
        if res.get("state") != "draft_ready":
            raise APIError(502, "revision_failed", "제안을 만들지 못했어요. 지시문을 바꾸거나 직접 수정해 주세요.")
        res_heading = res.get("heading")
        heading_out = narration_markup(res_heading) if res_heading else block.heading
        return BlockProposal(blockId=block.id, heading=heading_out, body=narration_markup(res.get("body", "")))

    def transcribe(self, user: User, image_png: bytes, key: str, figure_labels: list[str] | None = None,
                   expected: list[dict] | None = None, focus: dict | None = None) -> list[dict]:
        """The page's problems. `focus` names a problem whose figure facts failed its explanation: the page is read
        again on the stronger route with that problem's figure looked at once more (jobs._reread_figure)."""
        policy = self._policy_or_initial(user)
        res = self.pipeline.transcribe_page(
            GenerationRequest(
                teacher_id=user.id,
                domain_id=DOMAIN_ID,
                teacher_policy=policy,
                mode=self.mode,
                idempotency_key=key,
                direction={"escalate": True} if focus else {},
            ),
            image_png,
            mime="image/png",
            figure_labels=figure_labels,
            expected=expected,
            **({"focus": focus} if focus else {}),
        )
        if res.get("failure_code") == "budget_blocked":
            raise failure_error("budget_blocked")
        if res.get("state") != "draft_ready":
            if self.mode == "dev" and (stop := agent_stop(res.get("error_code"))):
                raise failure_error(stop)
            raise APIError(502, "transcription_failed", "문항을 읽지 못했어요. 직접 입력해 주세요.")
        return res.get("problems", [])

    def locate(self, user: User, image_png: bytes, key: str) -> list[dict]:
        """Where the page's figures and data tables are: [{kind, crop, problem, placement}], crops as page fractions
        (engine page_figures). A page the reader could not answer for has none; an absent agent or a spent quota
        ends the job like any page read."""
        policy = self._policy_or_initial(user)
        res = self.pipeline.locate_regions(
            GenerationRequest(teacher_id=user.id, domain_id=DOMAIN_ID, teacher_policy=policy, mode=self.mode,
                              idempotency_key=key, direction={}),
            image_png)
        if res.get("failure_code") == "budget_blocked":
            raise failure_error("budget_blocked")
        if res.get("state") != "draft_ready":
            if self.mode == "dev" and (stop := agent_stop(res.get("error_code"))):
                raise failure_error(stop)
            return []
        return res.get("regions", [])

    def close(self) -> None:
        self.store.close()
