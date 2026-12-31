"""Build the Markdown alert digest for new matching jobs."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from .models import Job, SourceResult


def render_digest(new_jobs: list[Job], results: list[SourceResult], run_at: str) -> str:
    """Run at is an ISO timestamp like '2026-12-31T14:05:00+00:00'."""
    try:
        stamp = datetime.fromisoformat(run_at).strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        stamp = run_at

    lines = [f"# New job matches — {stamp}", ""]
    lines.append(f"Found **{len(new_jobs)}** new matching job(s).")
    lines.append("")

    source_order: list[str] = []
    for r in results:
        if r.source not in source_order:
            source_order.append(r.source)
    for job in new_jobs:
        if job.source not in source_order:
            source_order.append(job.source)

    for name in source_order:
        group = [j for j in new_jobs if j.source == name]
        if not group:
            continue
        lines.append(f"## {name} ({len(group)})")
        lines.append("")
        for job in group:
            place = job.location or "location not listed"
            lines.append(f"- **{job.title}** — {job.company} — {place}")
            if job.matched_keyword:
                lines.append(f"  - matched keyword: `{job.matched_keyword}`")
            lines.append(f"  - [open posting]({job.url})")
        lines.append("")

    failed = [r for r in results if r.error]
    if failed:
        lines.append("## Sources that failed")
        lines.append("")
        for r in failed:
            lines.append(f"- **{r.source}**: {r.error}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def write_digest(
    reports_dir: str | Path, text: str, run_at: str
) -> Path:
    """Write reports/digest-YYYY-MM-DD.md. Later runs on the same day are appended."""
    folder = Path(reports_dir)
    folder.mkdir(parents=True, exist_ok=True)
    day = run_at[:10] if len(run_at) >= 10 else "run"
    path = folder / f"digest-{day}.md"

    if path.exists() and path.stat().st_size > 0:
        with path.open("a", encoding="utf-8") as fh:
            fh.write("\n---\n\n")
            fh.write(text)
    else:
        path.write_text(text, encoding="utf-8")
    return path
