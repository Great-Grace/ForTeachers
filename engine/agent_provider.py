"""Stage calls answered from outside the process: the teacher's own agent does the model work.

The pipeline calls `AgentProvider.invoke(spec)` like any provider. The call becomes a request in an `AgentBroker`
and the calling thread waits; a worker on the teacher's machine (`agent/worker.py` driving `claude -p` or
`codex exec`, or an agent following the skill) claims the request over HTTP, writes the JSON the stage asks for and
hands it back. The pipeline then checks the answer exactly as it checks an API's: schema, CAS, and a rejection goes
out as the stage's next request with `repair_feedback` and the rejected answer (`previous_output`) in its input.
The worker that answered can be told what the checks made of it (`AgentBroker.verdict`). Nothing here knows which
model answered.

One run can have several requests open at once (the independent answer runs beside the solution search, and a
tiebreak or a method label is asked from inside a check), so requests are kept by their own id, never one per run.
"""

from __future__ import annotations

import mimetypes
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from contracts import CallSpec, ProviderResult, decode_wire

# What a worker may report instead of an answer; anything else is recorded as "incomplete".
WORKER_ERRORS = frozenset({"quota", "network", "timeout", "incomplete", "unsupported", "output_limit"})
IMAGE_TYPES = ("image/png", "image/jpeg", "image/webp", "image/gif")


class AgentRequestError(ValueError):
    """A stage call this provider cannot hand to an agent."""


def stage_texts(spec: CallSpec) -> tuple[str, str]:
    """The call as two texts: the stage's instructions and its input JSON."""
    payload = spec.payload
    if "messages" in payload or not isinstance(payload.get("input"), list):
        raise AgentRequestError("unsupported payload shape")
    system, user = [], []
    for message in payload["input"]:
        texts = [part["text"] for part in message.get("content", []) if part.get("type") == "input_text"]
        (system if message.get("role") in ("developer", "system") else user).extend(texts)
    if not system or not user:
        raise AgentRequestError("a stage call needs instructions and an input")
    return "\n\n".join(system), "\n\n".join(user)


def stage_image(spec: CallSpec) -> tuple[bytes, str] | None:
    path = spec.payload.get("image_path")
    if not path:
        return None
    mime = mimetypes.guess_type(str(path))[0] or "image/png"
    if mime not in IMAGE_TYPES:
        raise AgentRequestError(f"unsupported image type {mime}")
    return Path(path).read_bytes(), mime


@dataclass
class _Ticket:
    id: str
    spec: CallSpec
    instructions: str
    input: str
    image: tuple[bytes, str] | None
    created: float
    done: threading.Event = field(default_factory=threading.Event)
    worker: str | None = None
    claimed: float | None = None
    claims: int = 0
    answer: dict | None = None

    def view(self) -> dict:
        route = self.spec.route
        return {
            "id": self.id,
            "stage": self.spec.stage,
            "request_key": self.spec.request_key,
            "instructions": self.instructions,
            "input": self.input,
            "schema": self.spec.response_schema,
            "image": self.image[1] if self.image else None,
            # Keys of the input JSON that many calls of this stage send unchanged, most stable first: the contract
            # and the catalogs, then the standards of the problem's semester. A worker may send them where its model
            # caches them; the input itself is always complete. The standards were left out until 2026-12-05 because
            # they change with the semester, but in the user text they were written to the cache again on every
            # explore call (5.9k of its 13.1k input tokens written, eight public problems): behind the
            # instructions they are written once per semester and then read.
            "shared": [key for group in getattr(self.spec, "shared", None) or () for key in group],
            # What the measured route would have used: a worker maps it to the nearest model it has.
            "hint": {"model": route.model, "effort": route.reasoning_effort,
                     "max_output_tokens": route.max_output_tokens},
        }


class AgentBroker:
    """The requests waiting for an agent, and who is answering.

    `wait_for_agent` is how long a request may stay unclaimed before its run is told no agent is connected;
    `lease` is how long a claimed request may stay unanswered before it goes back to the queue (once), so a worker
    that died mid-answer does not hold a problem forever.
    """

    # Verdicts are kept for a worker that asks a little later, then forgotten.
    VERDICTS_KEPT = 200

    def __init__(self, *, wait_for_agent: float = 600.0, lease: float = 900.0, seen_for: float = 45.0):
        self.wait_for_agent = wait_for_agent
        self.lease = lease
        self.seen_for = seen_for
        # What the run's checks made of each answer, by request id, oldest first: (verdict, reason).
        self._verdicts: dict[str, tuple[str, str]] = {}
        self._changed = threading.Condition()
        self._tickets: dict[str, _Ticket] = {}
        self._workers: dict[str, dict] = {}
        self._closed = False

    # --- the pipeline's side ---------------------------------------------------------------------------------

    def ask(self, spec: CallSpec) -> _Ticket:
        instructions, text = stage_texts(spec)
        ticket = _Ticket(secrets.token_hex(8), spec, instructions, text, stage_image(spec), time.monotonic())
        with self._changed:
            if self._closed:
                ticket.answer = {"error": "network", "message": "the server is shutting down"}
                ticket.done.set()
            else:
                self._tickets[ticket.id] = ticket
                self._changed.notify_all()
        return ticket

    def wait(self, ticket: _Ticket) -> dict:
        """The worker's answer, or the reason there is none."""
        while not ticket.done.wait(1.0):
            now = time.monotonic()
            with self._changed:
                if ticket.done.is_set():
                    break
                if ticket.claimed is None and now - ticket.created > self.wait_for_agent:
                    return self._drop(ticket, "agent_missing", "no agent claimed the request")
                if ticket.claimed is not None and now - ticket.claimed > self.lease:
                    if ticket.claims >= 2:
                        return self._drop(ticket, "timeout", "the agent did not answer in time")
                    # Back to the queue from now, so the next worker gets the full time to appear.
                    ticket.worker, ticket.claimed, ticket.created = None, None, now
                    self._changed.notify_all()
        with self._changed:
            self._tickets.pop(ticket.id, None)
        return ticket.answer or {"error": "incomplete", "message": "no answer"}

    def _drop(self, ticket: _Ticket, code: str, message: str) -> dict:
        self._tickets.pop(ticket.id, None)
        ticket.answer = {"error": code, "message": message}
        ticket.done.set()
        return ticket.answer

    def judge(self, request_id: str, verdict: str, reason: str = "") -> None:
        """The run checked the answer it was handed for this request: "accepted" or "rejected" with the reason."""
        with self._changed:
            self._verdicts.pop(request_id, None)
            self._verdicts[request_id] = (verdict, reason)
            while len(self._verdicts) > self.VERDICTS_KEPT:
                del self._verdicts[next(iter(self._verdicts))]
            self._changed.notify_all()

    # --- the worker's side -----------------------------------------------------------------------------------

    def claim(self, worker: str, *, backend: str = "", wait: float = 0.0) -> dict | None:
        """The oldest unclaimed request, waiting up to `wait` seconds for one."""
        deadline = time.monotonic() + max(0.0, wait)
        with self._changed:
            while True:
                now = time.monotonic()
                self._workers[worker] = {"backend": backend, "seen": now, "waiting": True}
                free = [t for t in self._tickets.values() if t.claimed is None and not t.done.is_set()]
                if free:
                    ticket = min(free, key=lambda t: t.created)
                    ticket.worker, ticket.claimed, ticket.claims = worker, now, ticket.claims + 1
                    self._workers[worker]["waiting"] = False
                    return ticket.view()
                if self._closed or now >= deadline:
                    self._workers[worker]["waiting"] = False
                    return None
                self._changed.wait(min(deadline - now, 5.0))

    def image(self, request_id: str) -> tuple[bytes, str] | None:
        with self._changed:
            ticket = self._tickets.get(request_id)
            return ticket.image if ticket else None

    def answer(self, request_id: str, worker: str, answer: dict) -> bool:
        """Hands an answer to the waiting run. False when the request is gone (answered, expired or reassigned)."""
        with self._changed:
            ticket = self._tickets.get(request_id)
            if ticket is None or ticket.done.is_set() or ticket.worker != worker:
                return False
            if worker in self._workers:
                self._workers[worker]["seen"] = time.monotonic()
            ticket.answer = answer
            ticket.done.set()
            return True

    def verdict(self, request_id: str, wait: float = 0.0) -> dict:
        """What the checks made of the answer to this request, waiting up to `wait` seconds for them:
        `{"verdict": "accepted" | "rejected" | "pending", "reason": ...}`. "pending" means not known yet (a check
        that waits for another stage, or a busy machine), never that anything is wrong; the reason of a rejection is
        the first line of the feedback its repair request carries."""
        deadline = time.monotonic() + max(0.0, wait)
        with self._changed:
            while request_id not in self._verdicts and not self._closed:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self._changed.wait(left)
            verdict, reason = self._verdicts.get(request_id, ("pending", ""))
        return {"verdict": verdict, "reason": reason}

    # --- the dashboard's side --------------------------------------------------------------------------------

    def status(self) -> dict:
        now = time.monotonic()
        with self._changed:
            tickets = list(self._tickets.values())
            busy = {t.worker for t in tickets if t.claimed is not None}
            # A worker counts as connected while it polls or holds a request it has not answered yet.
            workers = [{"name": name, "backend": state["backend"], "busy": name in busy}
                       for name, state in sorted(self._workers.items())
                       if name in busy or state["waiting"] or now - state["seen"] <= self.seen_for]
            return {
                "connected": bool(workers),
                "workers": workers,
                "waiting": sum(1 for t in tickets if t.claimed is None),
                "answering": sum(1 for t in tickets if t.claimed is not None),
            }

    def close(self) -> None:
        with self._changed:
            self._closed = True
            for ticket in list(self._tickets.values()):
                self._drop(ticket, "network", "the server is shutting down")
            self._changed.notify_all()


class AgentProvider:
    """A provider whose answers come through an `AgentBroker`."""

    is_live = False
    # The engine's "dev" mode: the same stages and checks, no price ledger (nothing is billed by us).
    is_dev = True
    PROVENANCE = "agent"
    model = ""
    # The broker's own deadlines decide; a stage deadline meant for an API call does not apply to an agent.
    timeout = 3600.0
    MAX_TIMEOUT = 3600.0

    def __init__(self, broker: AgentBroker):
        self.broker = broker

    def count_input_tokens(self, spec: CallSpec) -> int:
        instructions, text = stage_texts(spec)
        return (len(instructions) + len(text)) // 3

    def invoke(self, spec: CallSpec) -> ProviderResult:
        started = time.monotonic()

        def result(**fields) -> ProviderResult:
            return ProviderResult(fields.pop("output", None), provenance=self.PROVENANCE,
                                  latency_ms=(time.monotonic() - started) * 1000, **fields)

        try:
            ticket = self.broker.ask(spec)
        except (AgentRequestError, OSError) as error:
            return result(status="failed", error_code="unsupported", error_message=str(error))
        answer = self.broker.wait(ticket)
        model = answer.get("model") if isinstance(answer.get("model"), str) else None
        usage = answer.get("usage") if isinstance(answer.get("usage"), dict) else None
        if answer.get("error") or not isinstance(answer.get("output"), dict):
            code = answer.get("error")
            if code != "agent_missing" and code not in WORKER_ERRORS:
                code = "incomplete"
            return result(status="failed", error_code=code, model=model, response_id=ticket.id,
                          error_message=str(answer.get("message") or "")[:300])
        try:
            output = decode_wire(spec.stage, answer["output"])
        except (ValueError, TypeError, AttributeError, KeyError):
            return result(status="failed", error_code="invalid_output", model=model, usage=usage,
                          error_message="structured output could not be decoded", response_id=ticket.id)
        return result(output=output, status="completed", model=model, usage=usage, response_id=ticket.id)

    def judged(self, response: ProviderResult, verdict: str, reason: str = "") -> None:
        """The stage's checks on an answer this provider returned (stage_execution.StageExecution._judged), passed
        on for the worker that sent it. `response_id` is the request's id."""
        if response.provenance == self.PROVENANCE and response.response_id:
            self.broker.judge(response.response_id, verdict, reason)
