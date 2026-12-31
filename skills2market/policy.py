"""Find what a posting says about applicants using AI."""
from __future__ import annotations

import re

AI = r"\b(?:AI|A\.I\.|artificial intelligence|ChatGPT|LLMs?|large language models?)\b"
LIMIT = (r"(?:should|must|may|can|do|will) not (?:be )?(?:use|used|rely|submit|generate)|cannot (?:be )?use|"
         r"not (?:permitted|allowed|acceptable)|prohibit|refrain from|without (?:the )?(?:use|help|assistance|aid) of|"
         r"disqualif|don't use")
WHO = r"applica|candidate|interview|assessment|submi|resume|cover letter|your own"


def ai_policy(text: str | None) -> str:
    """The sentence(s) that limit applicants' use of AI, or "" when none was found."""
    hits = []
    for s in re.split(r"(?<=[.!?])\s+|\n+", text or ""):
        if re.search(AI, s) and re.search(LIMIT, s, re.I) and re.search(WHO, s, re.I):
            hits.append(s.strip(" \u2022*-"))
    return " ".join(hits)[:600]
