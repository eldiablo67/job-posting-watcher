"""Shared test setup: a local web server for the sample pages and a config builder.

All sample data is fictional. No test touches the internet.
"""

from __future__ import annotations

import functools
import http.server
import threading
import textwrap
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):  # keep test output clean
        pass


@pytest.fixture(scope="session")
def fixture_server() -> str:
    """Serve the fixtures folder on a free local port for the whole test session."""
    handler = functools.partial(_QuietHandler, directory=str(FIXTURES))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


DEFAULT_INCLUDE = [
    "help desk",
    "service desk",
    "it support",
    "technical support",
    "support specialist",
    "support engineer",
    "junior",
    "data analyst",
    "ai",
    "automation",
]

DEFAULT_EXCLUDE = [
    "senior",
    "lead",
    "manager",
    "head of",
    "marketing",
]

DEFAULT_LOCATIONS = [
    "canada",
    "ontario",
    "toronto",
    "mississauga",
    "remote - canada",
    "worldwide",
    "north america",
]


def make_config(
    tmp_path: Path,
    base_url: str,
    *,
    sources: list[dict] | None = None,
    include: list[str] | None = None,
    exclude: list[str] | None = None,
    locations: list[str] | None = None,
    delay: float = 0.0,
    name: str = "config.toml",
) -> Path:
    """Write a config.toml that points at the local fixture server and tmp folders."""
    if sources is None:
        sources = [greenhouse_source(base_url), html_source(base_url)]
    include = DEFAULT_INCLUDE if include is None else include
    exclude = DEFAULT_EXCLUDE if exclude is None else exclude
    locations = DEFAULT_LOCATIONS if locations is None else locations

    def toml_list(items: list[str]) -> str:
        return "[" + ", ".join(f'"{item}"' for item in items) + "]"

    lines = [
        "[settings]",
        'db_path = "data/jobs.db"',
        'reports_dir = "reports"',
        f"request_delay_seconds = {delay}",
        "timeout_seconds = 5",
        "retries = 1",
        "retry_backoff_seconds = 0.01",
        'user_agent = "JobPostingWatcherTests/1.0"',
        "",
        "[filters]",
        f"include = {toml_list(include)}",
        f"exclude = {toml_list(exclude)}",
        f"locations = {toml_list(locations)}",
        "",
    ]
    for src in sources:
        lines.append("[[sources]]")
        lines.append(f'name = "{src["name"]}"')
        lines.append(f'kind = "{src["kind"]}"')
        lines.append(f'url = "{src["url"]}"')
        for key, value in src.items():
            if key in {"name", "kind", "url"}:
                continue
            if isinstance(value, str):
                lines.append(f'{key} = "{value}"')
            else:
                lines.append(f"{key} = {value}")
        lines.append("")

    path = tmp_path / name
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def greenhouse_source(base_url: str) -> dict:
    return {
        "name": "Northwind Labs (sample)",
        "kind": "json",
        "url": f"{base_url}/greenhouse_sample.json",
        "jobs_path": "jobs",
        "title_path": "title",
        "url_path": "absolute_url",
        "location_path": "location.name",
        "posted_path": "updated_at",
    }


def remoteok_source(base_url: str) -> dict:
    return {
        "name": "Remote OK (sample)",
        "kind": "json",
        "url": f"{base_url}/remoteok_sample.json",
        "jobs_path": "",
        "title_path": "position",
        "url_path": "url",
        "company_path": "company",
        "location_path": "location",
    }


def html_source(base_url: str, *, mode: str = "http") -> dict:
    return {
        "name": "Acme Data Co (sample)",
        "kind": "html",
        "url": f"{base_url}/sample_careers.html",
        "mode": mode,
        "item_selector": "li.job-card",
        "title_selector": "h3 a",
        "location_selector": ".location",
        "posted_selector": ".posted",
    }


def js_source(base_url: str, *, mode: str = "browser") -> dict:
    return {
        "name": "JS Sample Co (sample)",
        "kind": "html",
        "url": f"{base_url}/js_careers.html",
        "mode": mode,
        "item_selector": "li.job-card",
        "title_selector": "h3 a",
        "location_selector": ".location",
    }
