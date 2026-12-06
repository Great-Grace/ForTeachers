"""Stage-level replay provider for deterministic offline regression tests."""

from __future__ import annotations

import copy

from contracts import CallSpec, ProviderResult
from providers import ProviderError


class StageReplayProvider:
    """Returns, per call of a stage, the next recorded output for that stage."""

    is_live: bool = False

    def __init__(self, outputs_by_stage: dict[str, list[dict]]):
        self.outputs_by_stage: dict[str, list[dict]] = {
            stage: [copy.deepcopy(item) for item in outputs]
            for stage, outputs in outputs_by_stage.items()
        }
        self.usage: dict[str, int] = {
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
        }

    def count_input_tokens(self, spec: CallSpec) -> int:
        return 1

    def invoke(self, spec: CallSpec) -> ProviderResult:
        stage = spec.stage
        outputs = self.outputs_by_stage.get(stage)
        if not outputs:
            raise ProviderError("replay_mismatch", f"No replay output left for stage: {stage}")
        output = outputs.pop(0)
        return ProviderResult(
            output=copy.deepcopy(output),
            status="completed",
            usage=copy.deepcopy(self.usage),
            response_id=f"stage-replay-{stage}",
            model=getattr(spec.route, "model", None) if hasattr(spec, "route") else None,
            latency_ms=0.0,
            provenance="stage_replay",
        )
