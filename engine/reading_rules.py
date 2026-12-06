"""Rules that find a reading which skipped part of a problem, from the text alone.

The page reader (page_transcription) asks again when one fires; the server (server.read_checks) shows the teacher what
to look at. Both use these, so a rule means the same thing in both places. Imports nothing but `re`.
"""
from __future__ import annotations

import re

POINTS = re.compile(r"\[\s*\d+(?:\.\d+)?\s*점\s*\]")
CONDITION_MENTION = re.compile(r"다음\s*조건")


def missing_condition(text: str) -> bool:
    """The text says "다음 조건" and then gives none: outside the sentence that says so there is nothing but the
    points mark and the choices. The conditions sit in a box on the page, and a reading can skip the whole box."""
    if not CONDITION_MENTION.search(text):
        return False
    body = POINTS.sub("", re.split(r"[①②③④⑤]", text, maxsplit=1)[0])
    rest = [part for part in re.split(r"(?<=[.?])\s+|\n+", body) if part.strip() and not CONDITION_MENTION.search(part)]
    return len(re.sub(r"\s+", "", "".join(rest))) < 8


TABLE_MENTION = re.compile(r"표준정규분포표|(?:다음|아래|오른쪽|위)\s*표(?:는|를|와|에|의|\s)")
BOX_MENTION = re.compile(r"<\s*보\s*기\s*>|보기에서")
# Any imperative ending (-시오, -어라/-여라) asks: 구하시오, 고르시오, and the middle-school 찾으시오 alike.
ASKS = re.compile(r"\?|？|시오|[어여]라|것은|구한 것")
BOX_ITEM = re.compile(r"ㄱ|\(가\)")  # a box lists ㄱ, ㄴ, ㄷ statements or (가), (나) steps


def missing_box(text: str) -> bool:
    """The text sends the reader to <보기> and no box item (ㄱ or (가)) stands before the choices: the box was
    skipped."""
    return bool(BOX_MENTION.search(text)) and not BOX_ITEM.search(re.split(r"[①②③④⑤]", text, maxsplit=1)[0])


def missing_question(text: str) -> bool:
    """Nothing in the text asks for anything: the last line of the problem, often under a figure, was skipped."""
    return len(re.sub(r"\s+", "", text)) >= 40 and not ASKS.search(text)
