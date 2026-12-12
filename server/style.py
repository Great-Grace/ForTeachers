"""The teacher's explanation style: the engine's TeacherPolicy as the screen shows it (ADR-012).

Granularity, emphasis and instructions go into the generation prompt; method preferences weigh path selection.
Saving makes a new policy version that the next generation uses. "풀이 방법" feedback proposes an engine
feedback event and approves it at once; the inferred granularity proposal waits for the teacher.
"""

from __future__ import annotations

import json
import statistics
import uuid
from typing import TYPE_CHECKING

from server.feedback import PROSE_KINDS, list_events
from server.models import (
    STYLE_LIMITS,
    APIError,
    MethodChoice,
    Problem,
    StyleInput,
    User,
)
from server.presentation import korean_or

if TYPE_CHECKING:
    from server.database import Database
    from server.worksheets import Worksheets

GRANULARITIES = ("coarse", "normal", "fine")
GRANULARITY_LABELS = {"coarse": "간단히", "normal": "보통", "fine": "자세히"}
# Moves every path has; preferring or avoiding them says nothing about the method.
ROUTINE_MOVES = frozenset({"routine_calculation", "substitution_check", "check"})
PREFER, AVOID = 2.0, -2.0
PROPOSAL_MIN_EDITS, SHORTER_RATIO, LONGER_RATIO = 5, 0.7, 1.3
SHORTER_WORDS, LONGER_WORDS = ("짧게", "간단히", "줄여"), ("자세히", "길게", "더 설명")


def _ro(word: str) -> str:
    """The particle after a word: 로 after a vowel or ㄹ, 으로 after any other final consonant."""
    code = ord(word[-1]) if word else 0
    if not 0xAC00 <= code <= 0xD7A3:
        return "로"
    final = (code - 0xAC00) % 28
    return "로" if final in (0, 8) else "으로"


def _store_errors():
    from store import StoreConflictError, StoreValidationError
    return StoreConflictError, StoreValidationError


def _path(candidate: dict) -> dict:
    """A stored candidate is the path itself or wraps it under "path"."""
    inner = candidate.get("path") if isinstance(candidate, dict) else None
    return inner if isinstance(inner, dict) else candidate


def _named_moves(path: dict) -> list[dict]:
    from method_names import method_name
    out = []
    for move in path.get("moves", []):
        name = method_name(move) if isinstance(move, str) else None
        # Routine bookkeeping (계산·대입 확인·검산) is in every path and says nothing about the method (사용자 결정 2026-11-04)
        if name and move not in ROUTINE_MOVES and move not in {m["id"] for m in out}:
            out.append({"id": move, "name": name})
    return out


def _verified(result, path: dict) -> bool:
    if "verified" in path:
        return bool(path["verified"])
    targets = {path.get("id"), *(step.get("id") for step in path.get("steps", [])),
               *(f"{path.get('id')}/{step.get('id')}" for step in path.get("steps", []))}
    mine = [c for c in result.checks if c.get("target") in targets]
    return bool(mine) and all(c.get("status") == "pass" for c in mine)


def _described_rules(rules) -> list[str]:
    """The approved rules of prose as the screen lists them."""
    from style_features import REGISTER_NAMES, valid_rules
    described = []
    for name, rule in valid_rules(rules).items():
        if name == "register":
            described.append(f"문체: {REGISTER_NAMES[rule]}")
        elif name == "sentence_length":
            described.append(f"문장 길이: {rule.get('max', rule.get('min'))}자 {'안팎 이하' if 'max' in rule else '안팎 이상'}")
        elif name == "connectives":
            described.append(f"연결어: {'적게' if rule == 'fewer' else '이어 쓰기'}")
    return described


class Style:
    def __init__(self, db: Database, store, worksheets: Worksheets):
        self.db, self.store, self.worksheets = db, store, worksheets

    # --- the style as the screen shows it ---

    def view(self, user: User) -> dict:
        from method_names import method_aliases, method_catalog
        policy = self.store.get_policy(user.id)
        preferences = policy.get("move_preferences") or {}
        aliases = method_aliases()
        # A move and its alias are one method on screen: the canonical id carries the choice, its own score first.
        methods: dict[str, str] = {}
        for move, score in sorted(preferences.items(), key=lambda item: item[0] not in aliases):
            if score:
                methods[aliases.get(move, move)] = "prefer" if score > 0 else "avoid"
        return {
            "policy": {
                "version": policy["version"], "granularity": policy.get("granularity", "normal"),
                "emphasis": list(policy.get("emphasis") or []), "instructions": policy.get("raw_instructions", ""),
                "methods": methods,
            },
            "styleRules": _described_rules(policy.get("style_rules")),
            "methodCatalog": [{"id": m["id"], "name": m["name"], "hint": m.get("hint", "")} for m in method_catalog()
                              if m["id"] not in ROUTINE_MOVES and m["id"] not in aliases],
            "versions": [{"version": v["version"], "createdAt": v["created_at"], "source": v["source"]}
                         for v in self.store.list_policy_versions(user.id)],
            "proposals": self._proposals(user, policy),
        }

    def save(self, user: User, request: StyleInput) -> dict:
        from method_names import method_aliases, method_name
        if len(request.instructions) > STYLE_LIMITS["instructions"]:
            raise APIError(422, "instructions_too_long", f"지시문은 {STYLE_LIMITS['instructions']}자까지 쓸 수 있어요.")
        emphasis = [e.strip() for e in request.emphasis if e.strip()]
        if len(emphasis) > STYLE_LIMITS["emphasis_count"]:
            raise APIError(422, "too_many_emphasis", f"강조할 점은 {STYLE_LIMITS['emphasis_count']}개까지 둘 수 있어요.")
        if any(len(e) > STYLE_LIMITS["emphasis_length"] for e in emphasis):
            raise APIError(422, "emphasis_too_long", f"강조할 점은 각각 {STYLE_LIMITS['emphasis_length']}자까지 쓸 수 있어요.")
        if any(method_name(move) is None for move in request.methods):
            raise APIError(422, "unknown_method", "알 수 없는 풀이 방법이 있어요. 목록에서 골라 주세요.")
        policy = self.store.get_policy(user.id)
        if policy["version"] != request.expectedVersion:
            raise APIError(409, "revision_conflict", "다른 곳에서 스타일이 바뀌었어요. 새로 불러온 뒤 저장해 주세요.")
        learned = policy.get("move_preferences") or {}
        aliases = method_aliases()
        preferences: dict[str, float] = {}
        for chosen, choice in request.methods.items():
            canonical = aliases.get(chosen, chosen)
            # The choice holds for every id of the same method, so a path that carries the alias is weighed too.
            for move in (canonical, *(alias for alias, target in aliases.items() if target == canonical)):
                # A learned weight whose sign already agrees is kept; a flipped or new choice gets the full weight.
                current = learned.get(move, 0)
                wanted = PREFER if choice == "prefer" else AVOID
                preferences[move] = current if current and (current > 0) == (wanted > 0) else wanted
        changes = {"granularity": request.granularity, "emphasis": emphasis,
                   "raw_instructions": request.instructions.strip(), "move_preferences": preferences}
        self._save(user, request.expectedVersion, changes, "settings")
        return self.view(user)

    def rollback(self, user: User, version: int) -> dict:
        conflict, _invalid = _store_errors()
        try:
            self.store.rollback_policy(user.id, version)
        except KeyError:
            raise APIError(404, "not_found", "해당 스타일 판본을 찾을 수 없어요.") from None
        except conflict:
            raise APIError(409, "revision_conflict", "다른 곳에서 스타일이 바뀌었어요. 새로 불러온 뒤 다시 시도해 주세요.") from None
        return self.view(user)

    def _save(self, user: User, expected: int, changes: dict, source: str) -> dict:
        conflict, invalid = _store_errors()
        try:
            return self.store.save_policy(user.id, expected, changes, source)
        except conflict:
            raise APIError(409, "revision_conflict", "다른 곳에서 스타일이 바뀌었어요. 새로 불러온 뒤 저장해 주세요.") from None
        except invalid as error:
            raise APIError(422, "invalid_style", "스타일 내용이 올바르지 않아요.") from error

    # --- the inferred proposal (ADR-012 §4) ---

    def _proposals(self, user: User, policy: dict) -> list[dict]:
        version = policy["version"]
        created = next((v["created_at"] for v in self.store.list_policy_versions(user.id) if v["version"] == version), None)
        with self.db.lock:
            events = list_events(self.db.connection, user.id, created)
            dismissed = {r["proposal"] for r in self.db.connection.execute(
                "SELECT proposal FROM style_dismissals WHERE owner=?", (user.id,))}
        ratios, edits = [], []
        for event in events:
            payload = event["payload"]
            if event["kind"] == "block_edited" and payload.get("kind") in PROSE_KINDS:
                before, after = (payload.get("before") or {}).get("body") or "", (payload.get("after") or {}).get("body") or ""
                if before.strip():
                    ratios.append(len(after) / len(before))
                    edits.append((before, after))
            elif event["kind"] == "assist_accepted":
                instruction = payload.get("instruction") or ""
                if any(word in instruction for word in SHORTER_WORDS):
                    ratios.append(0.5)
                elif any(word in instruction for word in LONGER_WORDS):
                    ratios.append(2.0)
        found = self._granularity_proposal(policy, ratios, dismissed)
        return found + self._style_proposals(policy, edits, dismissed)

    def _granularity_proposal(self, policy: dict, ratios: list[float], dismissed: set[str]) -> list[dict]:
        version = policy["version"]
        if len(ratios) < PROPOSAL_MIN_EDITS:
            return []
        median = statistics.median(ratios)
        current = policy.get("granularity", "normal")
        index = GRANULARITIES.index(current) if current in GRANULARITIES else 1
        if median <= SHORTER_RATIO and index > 0:
            target, title = GRANULARITIES[index - 1], "설명을 더 간단히 해 볼까요?"
            detail = f"최근 수정 {len(ratios)}건에서 글 길이가 중앙값 기준 {median:.0%}로 줄었어요."
        elif median >= LONGER_RATIO and index < len(GRANULARITIES) - 1:
            target, title = GRANULARITIES[index + 1], "설명을 더 자세히 해 볼까요?"
            detail = f"최근 수정 {len(ratios)}건에서 글 길이가 중앙값 기준 {median:.0%}로 늘었어요."
        else:
            return []
        proposal_id = f"granularity:{version}:{target}"
        if proposal_id in dismissed:
            return []
        label = GRANULARITY_LABELS[target]
        detail += f" 설명 세밀도를 '{label}'{_ro(label)} 바꾸면 다음 해설부터 적용돼요."
        return [{"id": proposal_id, "kind": "granularity", "title": title, "detail": detail, "target": target}]

    @staticmethod
    def _style_proposals(policy: dict, edits: list[tuple[str, str]], dismissed: set[str]) -> list[dict]:
        """Rules of prose the teacher's edits keep making (ADR-016 A): measured by the same features the narrate
        stage is then checked with, each shown with the sentences it was learned from."""
        from style_features import Edit, proposals
        found = []
        for proposal in proposals([Edit(before, after) for before, after in edits], policy.get("style_rules") or {}):
            target = json.dumps(proposal["rule"], ensure_ascii=False, sort_keys=True)
            proposal_id = f"style:{policy['version']}:{proposal['feature']}:{target}"[:200]
            if proposal_id in dismissed:
                continue
            found.append({"id": proposal_id, "kind": "style", "title": proposal["title"],
                          "detail": proposal["detail"] + " 반영하면 다음 해설부터 적용되고, 판본 기록에서 되돌릴 수 있어요.",
                          "target": target, "feature": proposal["feature"], "evidence": proposal["evidence"]})
        return found

    def _proposal(self, user: User, proposal_id: str) -> tuple[dict, dict]:
        policy = self.store.get_policy(user.id)
        proposal = next((p for p in self._proposals(user, policy) if p["id"] == proposal_id), None)
        if proposal is None:
            raise APIError(404, "not_found", "이 제안은 더 이상 유효하지 않아요.")
        return policy, proposal

    def approve_proposal(self, user: User, proposal_id: str) -> dict:
        policy, proposal = self._proposal(user, proposal_id)
        if proposal["kind"] == "style":
            from style_features import valid_rules
            rules = {**valid_rules(policy.get("style_rules")), proposal["feature"]: json.loads(proposal["target"])}
            self._save(user, policy["version"], {"style_rules": valid_rules(rules)}, "proposal")
        else:
            self._save(user, policy["version"], {"granularity": proposal["target"]}, "proposal")
        return self.view(user)

    def dismiss_proposal(self, user: User, proposal_id: str) -> dict:
        self._proposal(user, proposal_id)
        with self.db.transaction() as db:
            db.execute("INSERT OR IGNORE INTO style_dismissals(owner, proposal) VALUES (?,?)", (user.id, proposal_id))
        return self.view(user)

    # --- the candidate paths of one explanation and the teacher's choice among them ---

    def _run(self, user: User, worksheet_id: str, problem_id: str) -> tuple[Problem, object | None]:
        worksheet = self.worksheets.get(user, worksheet_id)
        problem = next((p for p in worksheet.problems if p.id == problem_id), None)
        if problem is None:
            raise APIError(404, "not_found", "문항을 찾을 수 없어요.")
        run_id = problem.solution.generationId if problem.solution else None
        result = self.store.get_result(run_id) if run_id else None
        if result is not None and result.teacher_id != user.id:
            result = None
        return problem, result

    @staticmethod
    def _paths(result) -> tuple[dict | None, list[tuple[dict, str]]]:
        """The selected path and every candidate with its teacher-facing name ("풀이 n" unless the engine named it
        in Korean)."""
        selected = result.selected_path
        candidates = [_path(c) for c in result.candidates if isinstance(c, dict)]
        if selected is not None and all(c.get("id") != selected.get("id") for c in candidates):
            candidates.insert(0, selected)
        named = [(path, korean_or(str(path.get("name") or ""), f"풀이 {n}")) for n, path in enumerate(candidates, 1)]
        return selected, named

    def methods(self, user: User, worksheet_id: str, problem_id: str) -> dict:
        _problem, result = self._run(user, worksheet_id, problem_id)
        if result is None or result.selected_path is None:
            return {"selected": None, "others": []}
        selected, named = self._paths(result)
        selected_id = selected.get("id")
        out_selected = next(({"id": path["id"], "name": name, "methods": _named_moves(path)}
                             for path, name in named if path.get("id") == selected_id), None)
        others = [{"id": path["id"], "name": name, "verified": _verified(result, path), "methods": _named_moves(path)}
                  for path, name in named if path.get("id") != selected_id]
        return {"selected": out_selected, "others": others}

    def method_feedback(self, user: User, worksheet_id: str, problem_id: str, choice: MethodChoice) -> dict:
        _problem, result = self._run(user, worksheet_id, problem_id)
        if result is None or result.selected_path is None:
            raise APIError(422, "no_generation", "이 해설은 생성 기록이 없어 풀이 방법을 반영할 수 없어요.")
        selected, named = self._paths(result)
        selected_moves = [m for m in selected.get("moves", []) if isinstance(m, str)]
        if choice.choice == "prefer":
            chosen_path = next((p for p, _ in named if p.get("id") == choice.pathId), None)
            if chosen_path is None:
                raise APIError(404, "not_found", "해당 후보 풀이를 찾을 수 없어요.")
            moves = [m for m in chosen_path.get("moves", []) if isinstance(m, str)]
            # What the chosen path does that the selected one did not; a path sharing every move falls back to
            # its first named method.
            chosen = next((m for m in moves if m not in selected_moves), None)
            if chosen is None:
                chosen = next((m["id"] for m in _named_moves(chosen_path)), None)
            rejected = [m for m in selected_moves if m not in moves and m not in ROUTINE_MOVES]
        else:
            chosen = None
            rejected = [m for m in selected_moves if m not in ROUTINE_MOVES]
        rejected = list(dict.fromkeys(m for m in rejected if m != chosen))
        if chosen is None and not rejected:
            raise APIError(422, "nothing_to_learn", "이 풀이에서 반영할 수 있는 방법이 없어요.")
        conflict, invalid = _store_errors()
        event = {"event_id": uuid.uuid4().hex, "generation_id": result.generation_id, "teacher_id": user.id,
                 "policy_version": result.policy_version, "chosen": chosen, "rejected": rejected, "rewrite": None,
                 "reason": f"method:{choice.choice}"}
        try:
            proposed = self.store.propose_feedback(event)
            if not proposed.get("can_apply", True):
                raise APIError(422, "nothing_to_learn", "이 풀이에서 반영할 수 있는 방법이 없어요.")
            policy = self.store.approve_feedback(event["event_id"], user.id)
        except KeyError:
            raise APIError(404, "not_found", "이 해설의 생성 기록을 찾을 수 없어요.") from None
        except conflict:
            raise APIError(409, "revision_conflict", "다른 곳에서 스타일이 바뀌었어요. 새로 불러온 뒤 다시 시도해 주세요.") from None
        except invalid as error:
            raise APIError(422, "nothing_to_learn", "이 풀이에서 반영할 수 있는 방법이 없어요.") from error
        return {"version": policy["version"]}
