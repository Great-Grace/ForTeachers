"""Server-only environment configuration; no .env loading."""

import os
from dataclasses import dataclass
from pathlib import Path

PROVIDERS = ("agent", "anthropic", "openai")


@dataclass(frozen=True, slots=True)
class Config:
    data_path: Path = Path(__file__).parent / "data"
    dist_path: Path = Path(__file__).parent.parent / "dist"
    host: str = "127.0.0.1"
    port: int = 8000
    max_upload: int = 20 * 1024 * 1024
    max_json: int = 2 * 1024 * 1024
    workers: int = 2
    problem_workers: int = 4  # problems of one job made at once
    # Pages of one reading job read at once. Each page is one model call of about 13 s, so 4 at a time made a
    # 20-page paper wait five rounds (95 s, QA 2026-11-24); the calls are independent and the cost is the same.
    read_workers: int = 10
    prepare: bool = True  # drafts start as soon as problems are read (ADR-010)
    # Text PDFs make their problems from the text layer, as before 2026-11-22, instead of from page images: the
    # way back if image reading must be turned off (server.upload_worker._process).
    text_problems: bool = False
    # Free space the data folder's volume must keep: below it health is degraded.
    disk_min_mb: int = 1024
    # A generation job tries its transient failures once more by itself (jobs.RETRIED); off for measurements.
    job_retry: bool = True
    max_jobs: int = 16
    event_timeout: float = 25
    # Who does the model work (ADR-015). "agent": the teacher's own agent answers each stage through the broker
    # (engine/agent_provider.py), nothing is billed by this program. "anthropic" / "openai":
    # the API with the teacher's own key, under the monthly cap below.
    provider: str = "agent"
    # The fixed stage routes (ADR-009). Under "agent" they are hints the worker maps to the models it has.
    model_profile: str = "claude"
    # The most an API key may spend in a month; only read when provider is an API.
    api_monthly_micro_usd: int = 20_000_000
    # How long a stage request waits for an agent to pick it up before its problem is left without a draft.
    agent_wait: float = 600.0
    # How long the answer route waits for the run's check of that answer before it replies "pending" (seconds,
    # 0 to 10): long enough for a schema and CAS check, short enough that a worker's request never hangs.
    agent_verdict_wait: float = 3.0
    # The port the dashboard is opened on when it differs from `port` (a container's published port).
    published_port: int | None = None
    # Experimental: label each solution step's methods with a separate model call and reject paths that use a
    # method the audience has not learned (engine/method_levels.py).
    method_check: bool = False

    @classmethod
    def from_env(cls) -> "Config":
        provider = os.environ.get("FORTEACHERS_PROVIDER") or "agent"
        if provider not in PROVIDERS:
            raise ValueError("FORTEACHERS_PROVIDER must be agent, anthropic or openai")
        model_profile = os.environ.get("FORTEACHERS_MODEL_PROFILE") or ("standard" if provider == "openai" else "claude")
        if model_profile not in ("standard", "economy", "claude"):
            raise ValueError("FORTEACHERS_MODEL_PROFILE must be standard, economy or claude")
        if (model_profile == "claude") == (provider == "openai"):
            raise ValueError("FORTEACHERS_MODEL_PROFILE claude goes with FORTEACHERS_PROVIDER agent or anthropic, "
                             "standard and economy with openai")
        published = os.environ.get("FORTEACHERS_PUBLISHED_PORT", "").strip()
        return cls(
            provider=provider,
            model_profile=model_profile,
            api_monthly_micro_usd=int(os.environ.get("FORTEACHERS_API_MONTHLY_MICRO_USD", "20000000")),
            agent_wait=max(1.0, float(os.environ.get("FORTEACHERS_AGENT_WAIT", "600"))),
            agent_verdict_wait=min(10.0, max(0.0, float(os.environ.get("FORTEACHERS_AGENT_VERDICT_WAIT", "3")))),
            published_port=int(published) if published else None,
            method_check=os.environ.get("FORTEACHERS_METHOD_CHECK") == "1",
            data_path=Path(os.environ.get("FORTEACHERS_DATA_PATH", str(cls().data_path))),
            host=os.environ.get("FORTEACHERS_HOST", "127.0.0.1"),
            port=int(os.environ.get("FORTEACHERS_PORT", "8000")),
            problem_workers=max(1, int(os.environ.get("FORTEACHERS_PROBLEM_WORKERS", "4"))),
            read_workers=max(1, int(os.environ.get("FORTEACHERS_READ_WORKERS", "10"))),
            disk_min_mb=max(1, int(os.environ.get("FORTEACHERS_DISK_MIN_MB", "1024"))),
            # Drafts made before the teacher asks would spend their subscription unasked: off unless turned on.
            prepare=os.environ.get("FORTEACHERS_PREPARE", "0") == "1",
            text_problems=os.environ.get("FORTEACHERS_TEXT_PROBLEMS", "0") == "1",
            job_retry=os.environ.get("FORTEACHERS_JOB_RETRY", "1") != "0",
        )
