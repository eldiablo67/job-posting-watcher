"""Keyword and location rules.

Rules are plain word boundaries, not substrings:
  "ai" matches "AI Engineer" but not "Email Marketing".
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .models import Job

# Words that only say how work is done, not where.
# A location made of only these words is treated as "not listed".
WORK_MODE_WORDS = ("remote-friendly", "remote friendly", "in-office", "in office", "on-site", "onsite", "distributed", "remote", "hybrid", "flexible")


def _pattern(term: str) -> re.Pattern[str]:
    return re.compile(r"(?<![a-z0-9])" + re.escape(term.strip().lower()) + r"(?![a-z0-9])")


def _place_part(location: str) -> str:
    """Drop work-mode words from a location string and return what is left."""
    text = " ".join(location.lower().split())
    for word in WORK_MODE_WORDS:
        text = re.sub(r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])", " ", text)
    return " ".join(text.replace("-", " ").replace(",", " ").replace("(", " ").replace(")", " ").split())


@dataclass(frozen=True)
class MatchResult:
    matched: bool
    keyword: str = ""
    reason: str = ""


class JobFilter:
    def __init__(self, include: list[str], exclude: list[str], locations: list[str]):
        self.include = [(t, _pattern(t)) for t in include if t.strip()]
        self.exclude = [(t, _pattern(t)) for t in exclude if t.strip()]
        self.locations = [(t, _pattern(t)) for t in locations if t.strip()]

    def match(self, job: Job) -> MatchResult:
        title = " ".join(job.title.lower().split())

        keyword = next((term for term, rx in self.include if rx.search(title)), None)
        if keyword is None:
            return MatchResult(False, reason="no include keyword")

        for term, rx in self.exclude:
            if rx.search(title):
                return MatchResult(False, reason=f"excluded word: {term}")

        location = " ".join(job.location.lower().split())
        place = _place_part(location)
        if self.locations and place:
            if not any(rx.search(place) for _, rx in self.locations):
                return MatchResult(False, reason=f"location not allowed: {job.location}")

        return MatchResult(True, keyword=keyword, reason="ok")
