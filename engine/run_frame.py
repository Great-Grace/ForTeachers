"""The frame every entry point of the pipeline runs in (generation, block revision, page reading): a run's identity
and counters, the check that the provider fits the request's mode, the cost and the closing pipeline record."""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from time import monotonic

from contracts import ContractError, GenerationResult, stable_hash
from stage_records import PipelineStop


class RunFrame:
    def _open_run(self, request):
        """The run's result (failed until a stage says otherwise) and its call counters. Nothing is stored yet."""
        result = GenerationResult(str(uuid.uuid4()), "failed", request.teacher_id, 1)
        runtime = {"calls": 0, "repair_used": False, "provider_results": [], "result": result}
        direction = request.direction if isinstance(request.direction, dict) else {}
        if direction.get("escalate") is True:  # the job's second try of an unverified or misread problem
            runtime["escalate"] = True
        return result, runtime

    def _check_provider_mode(self, request, *, replay: bool = False) -> None:
        """Only generation refuses a live provider under replay mode (`replay`); the single-stage operations never
        did."""
        if request.mode == "live" and getattr(self.provider, "is_live", False) is not True:
            raise ContractError("Live mode requires the actual OpenAI provider")
        if replay and request.mode == "replay" and getattr(self.provider, "is_live", False):
            raise ContractError("Replay mode cannot dispatch a live provider")
        # Development CLIs run without a ledger, so they pair only with dev mode and dev mode only with them.
        if (request.mode == "dev") != (getattr(self.provider, "is_dev", False) is True):
            raise ContractError("Dev mode requires a development provider, and only dev mode may use one")

    def _run_cost(self, request, run_id: str) -> dict:
        if request.mode == "live" and self.ledger:
            return self.ledger.summary(run_id)
        return {"actual_micro_usd": 0, "provenance": "offline_no_api_cost", "token_measurement": "not_measured"}

    def _close_run(self, result, request_hash, output_hash, started, status, *, artifact_data=None) -> None:
        """The run's last stage record: what was asked, what came out and what it cost. `started` is a monotonic()
        reading."""
        self._record(result, "pipeline", request_hash, output_hash, (monotonic() - started) * 1000, status=status,
                     terminal_state=result.state, failure_code=result.failure_code,
                     cost={k: v for k, v in result.cost.items() if k != "calls"}, artifact_data=artifact_data)

    @contextmanager
    def _operation(self, request, result, runtime, stage: str, operation: str, subject):
        """A run of one stage outside generation. Reserves the run, yields the dict the stage's accepted output goes
        into, and closes the run whether the stage passed or stopped: an empty dict is a failed run. `subject` is
        what the request hash is made from. Any error other than a stage stop leaves through here unrecorded, as
        before."""
        self._check_provider_mode(request)
        result.policy_version = self._profile(request)["version"]
        request_hash = stable_hash({stage: subject, "teacher": request.teacher_id})
        key = request.idempotency_key or f"{stage}:{request_hash}"
        self.store.begin_run(result.generation_id, request.teacher_id, result.policy_version, request_hash,
                             f"{key}:{result.generation_id}")
        started = monotonic()
        output: dict = {}
        try:
            yield output
            result.state = "draft_ready"
        except PipelineStop as e:
            result.state, result.reason = e.state, e.reason
            result.failure_code = e.code or "provider_failure"
        result.cost = self._run_cost(request, result.generation_id)
        result.provenance.update({"mode": request.mode, "operation": operation, "calls": runtime["calls"],
                                  "provider_results": runtime["provider_results"],
                                  "quality_repair_used": runtime["repair_used"]})
        self._close_run(result, request_hash, stable_hash(output) if output else None, started,
                        "completed" if output else "failed")
        self.store.save_result(result)
