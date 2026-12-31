import json

import pytest
import requests

from jobwatch.config import Config, Filters, Settings, Source
from jobwatch.sources import (
    BrowserUnavailable,
    FetchError,
    fetch_source,
    fetch_text,
    get_path,
    parse_html_jobs,
    parse_json_jobs,
)
from jobwatch.urls import canonicalize_url

from conftest import html_source, js_source


def _cfg(delay: float = 0.0) -> Config:
    return Config(
        settings=Settings(
            request_delay_seconds=delay,
            timeout_seconds=5,
            retries=1,
            retry_backoff_seconds=0.01,
            user_agent="tests",
        ),
        filters=Filters(),
        sources=[],
    )


def _source(src: dict) -> Source:
    return Source(**src)


def test_get_path():
    data = {"jobs": [{"title": "A"}]}
    assert get_path(data, "") is data
    assert get_path(data, "jobs.0.title") == "A"
    assert get_path(data, "jobs.5.title") is None
    assert get_path(data, "missing.path") is None


def test_parse_json_jobs_fields_and_url_cleanup():
    data = json.load(open("tests/fixtures/greenhouse_sample.json", encoding="utf-8"))
    jobs = parse_json_jobs(data, _source({
        "name": "Northwind (sample)",
        "kind": "json",
        "url": "http://x/greenhouse_sample.json",
        "jobs_path": "jobs",
        "title_path": "title",
        "url_path": "absolute_url",
        "location_path": "location.name",
        "posted_path": "updated_at",
    }))
    assert len(jobs) == 6
    first = jobs[0]
    assert first.title == "Junior IT Support Technician"
    assert first.url == "https://job-boards.greenhouse.io/northwind/jobs/101"
    assert first.location == "Toronto, ON"
    assert first.company == "Northwind (sample)"
    assert first.posted.startswith("2026-12-28")


def test_parse_json_jobs_skips_entries_without_title_or_url():
    jobs = parse_json_jobs([{"legal": "not a job"}, {"position": "Help Desk", "url": "https://example.test/1"}], _source({
        "name": "Remote OK (sample)",
        "kind": "json",
        "url": "http://x/api",
        "jobs_path": "",
        "title_path": "position",
        "url_path": "url",
        "company_path": "company",
        "location_path": "location",
    }))
    assert len(jobs) == 1
    assert jobs[0].title == "Help Desk"


def test_parse_json_jobs_needs_a_list():
    with pytest.raises(FetchError):
        parse_json_jobs({"jobs": "nope"}, _source({
            "name": "x", "kind": "json", "url": "http://x", "jobs_path": "jobs", "url_path": "url"
        }))


def test_parse_html_jobs_absolutizes_and_cleans_links():
    source = _source(html_source("https://careers.example.test", mode="http"))
    html = open("tests/fixtures/sample_careers.html", encoding="utf-8").read()
    jobs = parse_html_jobs(html, source)
    assert len(jobs) == 5
    assert jobs[0].title == "Data Analyst"
    assert jobs[0].url == "https://careers.example.test/careers/jobs/data-analyst"
    assert jobs[0].location == "Mississauga, ON"
    assert jobs[0].posted == "Posted 2 days ago"
    # the same job twice on the page (one with tracking params) becomes one URL
    assert jobs[0].url == jobs[1].url


def test_canonicalize_url():
    assert canonicalize_url("HTTPS://www.Example.com/jobs/1/?utm_source=x&b=2&a=1#top") == "https://example.com/jobs/1?a=1&b=2"
    assert canonicalize_url("https://job-boards.greenhouse.io/x/jobs/1?gh_src=abc") == "https://job-boards.greenhouse.io/x/jobs/1"
    assert canonicalize_url("https://example.com") == "https://example.com/"
    assert canonicalize_url("not a url") == "not a url"


def test_fetch_text_retries_then_succeeds(monkeypatch):
    calls = {"n": 0}

    class FakeSession:
        def get(self, url, headers=None, timeout=None):
            calls["n"] += 1
            if calls["n"] == 1:
                raise requests.ConnectionError("boom")
            resp = requests.Response()
            resp.status_code = 200
            resp._content = b"ok"
            return resp

    text = fetch_text("https://example.test", session=FakeSession(), retries=2, backoff=0, sleep=lambda _: None)
    assert text == "ok"
    assert calls["n"] == 2


def test_fetch_text_does_not_retry_404():
    calls = {"n": 0}

    class FakeSession:
        def get(self, url, headers=None, timeout=None):
            calls["n"] += 1
            resp = requests.Response()
            resp.status_code = 404
            return resp

    with pytest.raises(FetchError, match="HTTP 404"):
        fetch_text("https://example.test", session=FakeSession(), retries=3, backoff=0, sleep=lambda _: None)
    assert calls["n"] == 1


def test_fetch_json_source_over_http(fixture_server):
    source = _source({
        "name": "Northwind (sample)",
        "kind": "json",
        "url": f"{fixture_server}/greenhouse_sample.json",
        "jobs_path": "jobs",
        "title_path": "title",
        "url_path": "absolute_url",
        "location_path": "location.name",
    })
    jobs = fetch_source(source, _cfg())
    assert len(jobs) == 6


def test_fetch_html_source_over_http(fixture_server):
    jobs = fetch_source(_source(html_source(fixture_server)), _cfg())
    assert len(jobs) == 5
    assert jobs[0].url == f"{fixture_server}/careers/jobs/data-analyst"


def test_fetch_source_reports_http_error(fixture_server):
    source = _source({
        "name": "Broken", "kind": "json", "url": f"{fixture_server}/missing.json", "url_path": "url"
    })
    with pytest.raises(FetchError, match="HTTP 404"):
        fetch_source(source, _cfg())


def test_fetch_source_reports_bad_json(fixture_server):
    source = _source({
        "name": "Bad JSON", "kind": "json", "url": f"{fixture_server}/sample_careers.html", "url_path": "url"
    })
    with pytest.raises(FetchError, match="JSON parse error"):
        fetch_source(source, _cfg())


def _browser_works() -> bool:
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return False
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            browser.close()
        return True
    except Exception:
        return False


needs_browser = pytest.mark.skipif(not _browser_works(), reason="Playwright Chromium is not installed")


@needs_browser
def test_browser_source_renders_javascript_list(fixture_server):
    jobs = fetch_source(_source(js_source(fixture_server, mode="browser")), _cfg())
    assert [j.title for j in jobs] == [
        "Junior Software Developer",
        "Service Desk Analyst",
        "Senior Software Developer",
    ]
    assert jobs[0].location == "Toronto, ON"


@needs_browser
def test_auto_mode_falls_back_to_browser(fixture_server):
    jobs = fetch_source(_source(js_source(fixture_server, mode="auto")), _cfg())
    assert len(jobs) == 3


def test_auto_mode_without_browser_returns_empty_and_logs(fixture_server, monkeypatch):
    import jobwatch.sources as sources_mod

    def unavailable(*args, **kwargs):
        raise BrowserUnavailable("not installed")

    monkeypatch.setattr(sources_mod, "fetch_html_browser", unavailable)
    logs: list[str] = []
    jobs = fetch_source(_source(js_source(fixture_server, mode="auto")), _cfg(), log=logs.append)
    assert jobs == []
    assert any("browser fallback skipped" in line for line in logs)


def test_http_only_skips_browser_and_errors_for_browser_source(fixture_server):
    with pytest.raises(FetchError, match="http-only"):
        fetch_source(_source(js_source(fixture_server, mode="browser")), _cfg(), http_only=True)
