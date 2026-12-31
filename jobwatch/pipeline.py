"""The run loop: fetch, filter, de-dupe, save, digest."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Callable

from .config import Config, ConfigError, Source
from .digest import render_digest, write_digest
from .filters import JobFilter
from .models import Job, RunSummary, SourceResult
from .sources import FetchError, fetch_source
from .store import Store, load_known_urls


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _pick_sources(cfg: Config, only_source: str | None) -> list[Source]:
    if not only_source:
        return list(cfg.sources)
    chosen = [s for s in cfg.sources if s.name.lower() == only_source.lower()]
    if not chosen:
        names = ", ".join(s.name for s in cfg.sources)
        raise ConfigError(f"unknown source '{only_source}'. Known sources: {names}")
    return chosen


def run(
    cfg: Config,
    *,
    dry_run: bool = False,
    only_source: str | None = None,
    http_only: bool = False,
    now: Callable[[], str] = utc_now,
    log: Callable[[str], None] = lambda _msg: None,
    sleep: Callable[[float], None] = time.sleep,
) -> RunSummary:
    """Check the selected sources once and report new matching jobs.

    dry_run: fetch and filter, but write nothing (no DB rows, no digest).
    """
    started_at = now()
    sources = _pick_sources(cfg, only_source)
    job_filter = JobFilter(
        cfg.filters.include, cfg.filters.exclude, cfg.filters.locations
    )

    db_path = cfg.resolve(cfg.settings.db_path)
    known: set[str] = set()
    store: Store | None = None
    if dry_run:
        known = load_known_urls(db_path)
    else:
        store = Store(db_path)
        known = store.known_urls()

    results: list[SourceResult] = []
    new_jobs: list[Job] = []

    try:
        for index, source in enumerate(sources):
            src_started = now()
            result = SourceResult(source=source.name)
            try:
                jobs = fetch_source(
                    source, cfg, http_only=http_only, log=log
                )
            except FetchError as exc:
                result.error = str(exc)
            else:
                result.fetched = len(jobs)
                for job in jobs:
                    match = job_filter.match(job)
                    if not match.matched:
                        continue
                    result.matched += 1
                    if job.url in known:
                        if store is not None:
                            store.touch_job(job.url, src_started)
                        continue
                    saved_job = Job(
                        source=job.source,
                        company=job.company,
                        title=job.title,
                        url=job.url,
                        location=job.location,
                        posted=job.posted,
                        matched_keyword=match.keyword,
                    )
                    if store is not None:
                        inserted = store.insert_job(saved_job, src_started)
                        if not inserted:
                            continue
                    known.add(job.url)
                    new_jobs.append(saved_job)
                    result.new_count += 1

            if store is not None:
                store.record_run(
                    source=source.name,
                    started_at=src_started,
                    finished_at=now(),
                    fetched=result.fetched,
                    matched=result.matched,
                    new=result.new_count,
                    error=result.error,
                )
            results.append(result)

            if index < len(sources) - 1 and cfg.settings.request_delay_seconds > 0:
                sleep(cfg.settings.request_delay_seconds)
    finally:
        if store is not None:
            store.close()

    digest_path: str | None = None
    if new_jobs and not dry_run:
        text = render_digest(new_jobs, results, started_at)
        digest_path = str(write_digest(cfg.resolve(cfg.settings.reports_dir), text, started_at))

    return RunSummary(
        started_at=started_at,
        dry_run=dry_run,
        results=results,
        new_jobs=new_jobs,
        digest_path=digest_path,
    )
