"""Shared data types."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Job:
    """One job posting from one source."""

    source: str
    company: str
    title: str
    url: str
    location: str = ""
    posted: str = ""
    matched_keyword: str = field(default="", compare=False)


@dataclass
class SourceResult:
    """Outcome of checking one source in one run."""

    source: str
    fetched: int = 0
    matched: int = 0
    new_count: int = 0
    error: str | None = None


@dataclass
class RunSummary:
    """Outcome of one full run."""

    started_at: str
    dry_run: bool
    results: list[SourceResult]
    new_jobs: list[Job]
    digest_path: str | None = None

    @property
    def failed_sources(self) -> list[SourceResult]:
        return [r for r in self.results if r.error]

    @property
    def all_failed(self) -> bool:
        return bool(self.results) and len(self.failed_sources) == len(self.results)
