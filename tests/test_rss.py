"""Tests for the rss source kind (Job Bank Canada job feed and any RSS 2.0 / Atom feed)."""

from __future__ import annotations

from pathlib import Path

import pytest

from jobwatch.config import Config, Filters, Settings, Source, load_config
from jobwatch.errors import FetchError
from jobwatch.pipeline import run
from jobwatch.sources import fetch_source, parse_rss_jobs
from jobwatch.store import Store

FIXTURES = Path(__file__).parent / "fixtures"


def _source(url: str = "https://www.jobbank.gc.ca/jobsearch/feed/jobSearchRSSfeed?term=it&rows=100") -> Source:
    return Source(name="Job Bank Canada (sample)", kind="rss", url=url)


def _cfg() -> Config:
    return Config(
        settings=Settings(timeout_seconds=5, retries=0, request_delay_seconds=0),
        filters=Filters(),
        sources=[],
    )


RSS_SAMPLE = (FIXTURES / "jobbank_rss_sample.xml").read_text(encoding="utf-8")


def test_parse_rss_jobs_fields():
    jobs = parse_rss_jobs(RSS_SAMPLE, _source())
    assert len(jobs) == 4  # the item without a link is skipped
    first = jobs[0]
    assert first.title == "information technology (IT) support technician"
    assert first.url == "https://jobbank.gc.ca/jobsearch/jobposting/50980606"
    assert first.company == "Karmakarah Technologies Inc."
    assert first.location == "Mississauga (ON)"
    assert first.posted == "2026-12-30T16:00:00Z"
    assert first.source == "Job Bank Canada (sample)"
    # HTML entity in the employer name is decoded
    assert jobs[1].company == "Ontario Wholesale Energy Gas & Electric"
    assert jobs[1].location == "Toronto (ON)"
    assert jobs[2].title == "senior support analyst"


def test_parse_rss_jobs_without_employer_or_location():
    xml = """<rss version="2.0"><channel>
      <item><title>Help Desk Technician</title><link>https://example.test/jobs/1</link>
      <description>No structured fields here</description></item>
    </channel></rss>"""
    jobs = parse_rss_jobs(xml, _source("https://example.test/feed.xml"))
    assert len(jobs) == 1
    assert jobs[0].company == "Job Bank Canada (sample)"  # falls back to the source name
    assert jobs[0].location == ""


def test_parse_rss_jobs_atom_feed():
    xml = """<feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <title>Junior IT Support Technician</title>
        <link rel="alternate" href="https://example.test/jobs/42?utm_source=feed"/>
        <summary>Location: Toronto (ON) Employer: Sample Co Salary: $20 hourly</summary>
        <updated>2026-12-30T12:00:00Z</updated>
      </entry>
    </feed>"""
    jobs = parse_rss_jobs(xml, _source("https://example.test/atom.xml"))
    assert len(jobs) == 1
    assert jobs[0].url == "https://example.test/jobs/42"
    assert jobs[0].company == "Sample Co"
    assert jobs[0].location == "Toronto (ON)"
    assert jobs[0].posted == "2026-12-30T12:00:00Z"


def test_parse_rss_jobs_bad_xml():
    with pytest.raises(FetchError, match="RSS/Atom parse error"):
        parse_rss_jobs("<rss><channel><item>", _source())


def test_fetch_rss_source_over_http(fixture_server):
    source = _source(f"{fixture_server}/jobbank_rss_sample.xml")
    jobs = fetch_source(source, _cfg())
    assert len(jobs) == 4


def test_rss_source_config_needs_url(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(
        '[settings]\nrequest_delay_seconds = 0\n\n[[sources]]\nname = "Job Bank"\nkind = "rss"\n',
        encoding="utf-8",
    )
    with pytest.raises(Exception, match="url"):
        load_config(path)


def _write_rss_config(tmp_path: Path, feed_url: str) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(
        "[settings]\n"
        'db_path = "data/jobs.db"\n'
        'reports_dir = "reports"\n'
        "request_delay_seconds = 0\n"
        "timeout_seconds = 5\n"
        "retries = 0\n"
        "\n[filters]\n"
        'include = ["it support", "information technology", "technical support", "support specialist", "support analyst", "help desk", "senior"]\n'
        'exclude = ["senior"]\n'
        'locations = ["ontario", "mississauga", "toronto", "concord"]\n'
        "\n[[sources]]\n"
        'name = "Job Bank Canada (sample)"\n'
        'kind = "rss"\n'
        f'url = "{feed_url}"\n',
        encoding="utf-8",
    )
    return path


def test_pipeline_with_rss_source_end_to_end(tmp_path, fixture_server):
    cfg_path = _write_rss_config(tmp_path, f"{fixture_server}/jobbank_rss_sample.xml")
    cfg = load_config(cfg_path)

    first = run(cfg, now=lambda: "2026-12-31T12:00:00+00:00", sleep=lambda _: None)
    assert first.failed_sources == []
    # "senior support analyst" is excluded by the "senior" word; "cook" has no include word.
    assert [(j.title, j.company, j.location) for j in first.new_jobs] == [
        ("information technology (IT) support technician", "Karmakarah Technologies Inc.", "Mississauga (ON)"),
        (
            "technical support specialist - information technology (IT)",
            "Ontario Wholesale Energy Gas & Electric",
            "Toronto (ON)",
        ),
    ]
    digest = Path(first.digest_path).read_text(encoding="utf-8")
    assert "Karmakarah Technologies Inc." in digest
    assert "jobposting/50980606" in digest

    second = run(cfg, now=lambda: "2026-12-31T13:00:00+00:00", sleep=lambda _: None)
    assert second.new_jobs == []
    with Store(cfg.resolve(cfg.settings.db_path)) as store:
        assert len(store.list_jobs()) == 2
