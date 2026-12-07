"""Fixed, versioned routes for the model-backed harness stages."""

import json
import os

from contracts import RouteSpec
from ledger import ANTHROPIC_PRICE_VERSION, DEEPSEEK_PRICE_VERSION, GLM_PRICE_VERSION

PROFILES = ("standard", "economy", "claude")
# Claude routes (ADR-009): the stages that read and label use Haiku 5.5; the stages whose output a teacher sees
# (solving, the independent answer, narration) use Sonnet 5.5. A quality repair of the solution stays on Sonnet with the
# profile's effort one step up: it passed 12 of 12 repairs at about $0.029 each, Opus 5.5 high 12 of 13 at about $0.054
# (the miss an undecodable output; h1 and E4, 2026-10-23). Output limits include adaptive thinking, which the Messages API
# counts against max_tokens, so they run larger than the OpenAI routes. Input caps include the structured-output
# schema, which count_tokens bills as input (extract measured 8.5k on 2026-10-22); the reservation uses the counted
# input, so a higher cap raises no cost.
CLAUDE_ROUTES = {
    # Haiku thinks at every effort and its thinking counts against the output limit: two long problems ended at
    # 4000 before the facts were written (QA 2026-11-16).
    "extract": (("claude-haiku-5-5", "low"), ("claude-sonnet-5-5", "medium"), 16000, 8000),
    # A 고3 explore runs 13-16k tokens (the audience guide alone is 8k characters): a proof-box problem of 900
    # characters stopped at the old 16000 before any call (QA 2026-11-15).
    "explore": (("claude-sonnet-5-5", "high"), ("claude-sonnet-5-5", "high"), 24000, 24000),
    # The independent answer runs on Haiku 5.5, which thinks at every effort; Sonnet 5.5 thinks only from xhigh and
    # answered 4 of 6 wrong at low, medium and high, Haiku none of 8 (2026-10-22, the E0 crosscheck misses). The second
    # opinion on a lone disagreement is Sonnet at xhigh.
    "crosscheck": (("claude-haiku-5-5", "high"), ("claude-sonnet-5-5", "xhigh"), 12000, 8000),
    # Narration is written by Haiku 5.5 first and repaired by Sonnet 5.5 (user decision, 2026-12-05): on eight public
    # problems Haiku's first narration passed on 7 of 8 (the other repaired by Sonnet), all answers right, at about a
    # quarter of Sonnet's narration cost. Its thinking counts against the output limit: one narration used 7,963.
    "narrate": (("claude-haiku-5-5", "low"), ("claude-sonnet-5-5", "medium"), 12000, 16000),
    "revise": (("claude-haiku-5-5", "low"), ("claude-sonnet-5-5", "low"), 8000, 3000),
    "classify": (("claude-haiku-5-5", "low"), ("claude-sonnet-5-5", "low"), 24000, 4000),
    # A page is read by Sonnet 5.5 (user decision, 2026-11-15). Haiku 5.5 at low read the formulas right but left
    # out whole boxes: on the six pages of five mock exams that had lost a condition box, a <보기> box, a question
    # or a table, Haiku lost them again on five and Sonnet read all six on its first try. The rule checks
    # (page_transcription.check_transcription) still send a broken reading back, one effort higher. Reading a
    # 20-page paper costs about $0.4 this way (about $0.02 a page) against $0.05-0.15 with Haiku first.
    "transcribe": (("claude-sonnet-5-5", "medium"), ("claude-sonnet-5-5", "high"), 16000, 12000),
    # Where a page's figures and tables are (replaced the layout model, 2026-12-07): Sonnet 5.5 found all 20 figures
    # of our own 5-page worksheet with their problem numbers, at about $0.01 a page (docs/reports/FIGURE_BOXES_EVAL.md).
    "locate": (("claude-sonnet-5-5", "medium"), ("claude-sonnet-5-5", "high"), 8000, 4000),
    # An explanation drawing (F8) places exact coordinates; its repair thinks (Sonnet 5.5 thinks from xhigh).
    "illustrate": (("claude-sonnet-5-5", "medium"), ("claude-sonnet-5-5", "xhigh"), 16000, 12000),
}


# Experiments only: FORTEACHERS_CLAUDE_ROUTES='{"explore": {"first": ["claude-haiku-5-5", "high"], "fixed": true}}'
# replaces a claude stage's first and/or retry (model, effort); "fixed" keeps the route's effort over the problem
# profile's. The models must be priced in the ledger.
CLAUDE_MODELS = ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5", "deepseek-flash", "glm-flash")
# A DeepSeek route (experiments only; a public server refuses FORTEACHERS_CLAUDE_ROUTES, server/config.py): it has no
# token-count endpoint and its tokenizer is not Claude's, so the reservation takes the whole input cap, which is set
# wide enough for any of our stage inputs; thinking counts against its output limit (deepseek_provider).
DEEPSEEK_LIMITS = (64000, 32000)
# Open models a measured stage may move to: the route's provider and price version (served by OpenGateway when its key
# is set, server.harness).
OPEN_MODELS = {"deepseek-flash": ("deepseek", DEEPSEEK_PRICE_VERSION), "glm-flash": ("zai", GLM_PRICE_VERSION)}
CLAUDE_EFFORTS = ("low", "medium", "high", "xhigh", "max")


def claude_overrides(raw: str | None) -> dict:
    if not raw:
        return {}
    data = json.loads(raw)
    for stage, override in data.items():
        if stage not in CLAUDE_ROUTES or not isinstance(override, dict) or set(override) - {"first", "retry", "fixed"}:
            raise ValueError(f"Bad FORTEACHERS_CLAUDE_ROUTES entry for {stage!r}")
        for key in ("first", "retry"):
            if key in override:
                model, effort = override[key]
                if model not in CLAUDE_MODELS or effort not in CLAUDE_EFFORTS:
                    raise ValueError(f"Bad FORTEACHERS_CLAUDE_ROUTES {stage}.{key}: {override[key]!r}")
    return data


class ModelRouter:
    def __init__(self, profile: str = "standard"):
        if profile not in PROFILES:
            raise ValueError(f"Unknown model profile: {profile!r}")
        self.profile = profile
        self.overrides = claude_overrides(os.environ.get("FORTEACHERS_CLAUDE_ROUTES")) if profile == "claude" else {}

    def honors_effort(self, stage: str) -> bool:
        """Whether the problem profile's effort (ADR-008) replaces the route's own. The claude crosscheck keeps its
        route: its effort chooses whether Sonnet thinks at all, not how long."""
        if self.profile != "claude":
            return True
        return not (stage in ("crosscheck", "illustrate") or self.overrides.get(stage, {}).get("fixed"))

    def resolve(self, stage: str, repair: bool = False) -> RouteSpec:
        if self.profile == "claude":
            if stage not in CLAUDE_ROUTES:
                raise ValueError(f"No model route for stage: {stage}")
            first, retry, max_in, max_out = CLAUDE_ROUTES[stage]
            override = self.overrides.get(stage, {})
            first, retry = tuple(override.get("first", first)), tuple(override.get("retry", retry))
            model, effort = retry if repair else first
            if model in OPEN_MODELS:
                provider, price_version = OPEN_MODELS[model]
                return RouteSpec(stage, model, effort, *DEEPSEEK_LIMITS, price_version=price_version,
                                 provider=provider)
            return RouteSpec(stage, model, effort, max_in, max_out, price_version=ANTHROPIC_PRICE_VERSION,
                             provider="anthropic")

        if self.profile == "economy":
            routes = {
                "extract": ("gpt-6.1-sol" if repair else "gpt-6-luna", "medium" if repair else "low", 8000, 2000),
                "explore": ("gpt-6.1-sol", "high" if repair else "medium", 8000, 6000),
                "crosscheck": ("gpt-6.1-sol", "high" if repair else "medium", 8000, 4000),
                "narrate": ("gpt-6.1-sol" if repair else "gpt-6-luna", "low", 6000, 3000),
                "revise": ("gpt-6.1-sol" if repair else "gpt-6-luna", "low", 4000, 1500),
                "classify": ("gpt-6.1-sol" if repair else "gpt-6-luna", "low", 20000, 2000),
                "transcribe": ("gpt-6.1-sol", "low", 8000, 6000),
                "locate": ("gpt-6.1-sol", "low", 4000, 2000),
                "illustrate": ("gpt-6.1-sol", "high" if repair else "medium", 10000, 4000),
            }
        else:
            routes = {
                "extract": ("gpt-6.1-sol", "medium" if repair else "low", 8000, 2000),
                "explore": ("gpt-6.1-sol", "high" if repair else "medium", 8000, 6000),
                "crosscheck": ("gpt-6.1-sol", "high" if repair else "medium", 8000, 4000),
                "narrate": ("gpt-6.1-sol" if repair else "gpt-6-luna", "low", 6000, 3000),
                "revise": ("gpt-6.1-sol" if repair else "gpt-6-luna", "low", 4000, 1500),
                "classify": ("gpt-6.1-sol" if repair else "gpt-6-luna", "low", 20000, 2000),
                "transcribe": ("gpt-6.1-sol", "low", 8000, 6000),
                "locate": ("gpt-6.1-sol", "low", 4000, 2000),
                "illustrate": ("gpt-6.1-sol", "high" if repair else "medium", 10000, 4000),
            }
        if stage not in routes:
            raise ValueError(f"No model route for stage: {stage}")
        return RouteSpec(stage, *routes[stage])

    def uses(self, provider: str) -> bool:
        """Whether any stage override routes to this provider (the harness then adds it beside the profile's own)."""
        return any(self.resolve(stage, repair).provider == provider
                   for stage in self.overrides for repair in (False, True))
