"""Rule checks on what was read into each problem, before any explanation is paid for.

The reader (a text layer or a page image read by a model) can put two problems into one, leave a footer in a
problem, or misread a number. These rules find such readings from the text alone, with no model call, and say what
to look at. They run on every save for the problems the teacher has not confirmed yet; a confirmed problem has
been compared with the source by a person, so it carries none.
"""

from __future__ import annotations

import re

from reading_rules import POINTS, TABLE_MENTION, missing_box, missing_condition, missing_question

from server.models import Problem, Worksheet

MARKS = "①②③④⑤"
FURNITURE = re.compile(r"저작권|무단\s*(?:전재|복제|배포)|[*※＊]\s*확인\s*사항|답안지의\s*해당란")
FIGURE_MENTION = re.compile(r"그림과\s*같이|(?:다음|아래|오른쪽|위)\s*그림|그림은|그림에서|그림의|그래프가\s*그림")
LONG_TEXT = 2000  # a 수능 problem with its choices in LaTeX stays well under this; two glued together do not
DUPLICATE_MIN = 30


def _plain(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _number(problem: Problem) -> int | None:
    return int(problem.number) if problem.number.isascii() and problem.number.isdigit() else None


def _text_issues(problem: Problem) -> list[str]:
    text = problem.text
    issues: list[str] = []
    points = len(POINTS.findall(text))
    if points > 1:
        issues.append(f"배점 표시가 {points}번 나와요. 두 문항이 하나로 합쳐졌는지 확인해 주세요.")
    counts = [text.count(mark) for mark in MARKS]
    if max(counts) > 1 and sum(count > 1 for count in counts) >= 3:
        issues.append("선지 번호(①~⑤)가 두 번씩 나와요. 두 문항이 하나로 합쳐졌는지 확인해 주세요.")
    else:
        present = [count > 0 for count in counts]
        if sum(present) >= 3 and present != sorted(present, reverse=True):
            missing = "·".join(mark for mark, has in zip(MARKS, present) if not has and any(present[MARKS.index(mark):]))
            issues.append(f"선지 {missing}이(가) 보이지 않아요. 선지가 빠졌는지 확인해 주세요.")
    if FURNITURE.search(text):
        issues.append("문제지의 꼬리말이나 안내문이 섞였어요. 본문에서 지워 주세요.")
    if len(text) > LONG_TEXT:
        issues.append("본문이 유난히 길어요. 다른 문항의 글이 섞였는지 확인해 주세요.")
    if FIGURE_MENTION.search(text) and not problem.assets and not problem.needsFigure and not problem.blocks:
        issues.append("본문에 그림이 나오는데 붙은 그림이 없어요. 풀이에 그림이 필요하면 아래에서 표시해 주세요.")
    if missing_condition(text):
        issues.append("본문이 '다음 조건'이라고 하는데 조건이 보이지 않아요. 원문의 조건 상자가 빠졌는지 확인해 주세요.")
    if missing_box(text):
        issues.append("본문이 <보기>를 가리키는데 보기 항목(ㄱ, ㄴ, ㄷ 또는 (가), (나))이 보이지 않아요. 원문의 보기 상자가 빠졌는지 확인해 주세요.")
    if missing_question(text):
        issues.append("무엇을 구하라는 문장이 보이지 않아요. 원문의 마지막 문장이 빠졌는지 확인해 주세요.")
    if TABLE_MENTION.search(text) and not any(block.kind == "table" for block in problem.blocks):
        issues.append("본문에 표가 나오는데 붙은 표가 없어요. 원문의 표가 빠졌는지 확인해 주세요.")
    return issues


def read_issues(problems: list[Problem]) -> dict[str, list[str]]:
    """Problem id → what to check, for unconfirmed problems with text. Numbers are compared inside one section (the
    same elective, or none): a number that falls or repeats is flagged, a section starting over at 1 is not, and
    a lone "1" between n and n+2 is a misread n+1."""
    found: dict[str, list[str]] = {}
    seen_text: dict[str, Problem] = {}
    for at, problem in enumerate(problems):
        if not problem.text.strip():
            continue
        issues = [] if problem.confirmed else _text_issues(problem)
        number = _number(problem)
        before = problems[at - 1] if at else None
        after = problems[at + 1] if at + 1 < len(problems) else None
        previous = _number(before) if before is not None and before.subject == problem.subject else None
        following = _number(after) if after is not None and after.subject == problem.subject else None
        if not problem.confirmed and number is not None and previous is not None and before is not None:
            label = f"{before.number}번"
            if number == previous:
                issues.append(f"앞 문항과 번호가 같아요({label}). 번호나 문항 나눔을 확인해 주세요.")
            elif number < previous and not (number == 1 and following != previous + 2):
                issues.append(f"번호가 앞 문항({label})과 이어지지 않아요. 번호를 확인해 주세요.")
        key = _plain(problem.text)
        if len(key) >= DUPLICATE_MIN:
            twin = seen_text.get(key)
            if twin is not None and not problem.confirmed:
                issues.append(f"{twin.number}번과 본문이 똑같아요. 같은 문항이 두 번 들어갔는지 확인해 주세요.")
            seen_text.setdefault(key, problem)
        if issues:
            found[problem.id] = issues[:8]
    return found


def with_read_issues(worksheet: Worksheet) -> Worksheet:
    """The worksheet with every problem's readIssues set from the rules (and nothing else changed)."""
    found = read_issues(worksheet.problems)
    if all(p.readIssues == found.get(p.id, []) for p in worksheet.problems):
        return worksheet
    return worksheet.model_copy(update={"problems": [
        p if p.readIssues == found.get(p.id, []) else p.model_copy(update={"readIssues": found.get(p.id, [])})
        for p in worksheet.problems]})
