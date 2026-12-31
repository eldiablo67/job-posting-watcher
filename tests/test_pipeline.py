from pathlib import Path

from jobwatch.config import load_config
from jobwatch.pipeline import run
from jobwatch.store import Store

from conftest import (
    greenhouse_source,
    html_source,
    make_config,
    remoteok_source,
)

# Expected matches from the sample data with DEFAULT_INCLUDE / EXCLUDE / LOCATIONS:
#   greenhouse: Junior IT Support Technician, AI Engineer Applied, Technical Support Engineer  -> 3
#   html page:  Data Analyst (listed twice, one URL after cleanup)                               -> 1
#   rejected:   Senior IT Support Specialist, Email Marketing Manager, Customer Support
#               (Remote, United Kingdom), Help Desk Agent (Remote, United Kingdom), Head of Marketing
EXPECTED_FIRST_RUN = 4


def test_first_run_finds_new_jobs_and_writes_digest(tmp_path, fixture_server):
    cfg = load_config(make_config(tmp_path, fixture_server))
    summary = run(cfg, now=lambda: "2026-12-31T12:00:00+00:00", sleep=lambda _: None)

    assert summary.failed_sources == []
    assert len(summary.new_jobs) == EXPECTED_FIRST_RUN
    titles = {j.title for j in summary.new_jobs}
    assert titles == {
        "Junior IT Support Technician",
        "AI Engineer, Applied",
        "Technical Support Engineer",
        "Data Analyst",
    }
    # results per source
    by_source = {r.source: r for r in summary.results}
    assert by_source["Northwind Labs (sample)"].fetched == 6
    assert by_source["Northwind Labs (sample)"].matched == 3
    assert by_source["Northwind Labs (sample)"].new_count == 3
    assert by_source["Acme Data Co (sample)"].fetched == 5
    assert by_source["Acme Data Co (sample)"].matched == 2  # the sample page lists Data Analyst twice
    assert by_source["Acme Data Co (sample)"].new_count == 1

    digest = Path(summary.digest_path)
    assert digest.name == "digest-2026-12-31.md"
    text = digest.read_text(encoding="utf-8")
    assert "Found **4** new matching job(s)." in text
    assert "Junior IT Support Technician" in text
    assert "https://job-boards.greenhouse.io/northwind/jobs/101" in text
    assert "gh_src" not in text

    with Store(cfg.resolve(cfg.settings.db_path)) as store:
        assert len(store.list_jobs()) == EXPECTED_FIRST_RUN
        history = store.history()
        assert len(history) == 2
        assert all(row["error"] is None for row in history)


def test_second_run_reports_no_new_jobs(tmp_path, fixture_server):
    cfg = load_config(make_config(tmp_path, fixture_server))
    first = run(cfg, now=lambda: "2026-12-31T12:00:00+00:00", sleep=lambda _: None)
    assert len(first.new_jobs) == EXPECTED_FIRST_RUN

    second = run(cfg, now=lambda: "2026-12-31T13:00:00+00:00", sleep=lambda _: None)
    assert second.new_jobs == []
    assert second.digest_path is None
    with Store(cfg.resolve(cfg.settings.db_path)) as store:
        assert len(store.list_jobs()) == EXPECTED_FIRST_RUN
        rows = store.history(limit=10)
        assert len(rows) == 4
        newest = [r for r in rows if r["started_at"] == "2026-12-31T13:00:00+00:00"]
        assert all(r["new"] == 0 and r["matched"] > 0 for r in newest)


def test_dry_run_writes_nothing(tmp_path, fixture_server):
    cfg = load_config(make_config(tmp_path, fixture_server))
    summary = run(cfg, dry_run=True, now=lambda: "2026-12-31T12:00:00+00:00", sleep=lambda _: None)

    assert len(summary.new_jobs) == EXPECTED_FIRST_RUN
    assert summary.digest_path is None
    assert not cfg.resolve(cfg.settings.db_path).exists()
    assert not cfg.resolve(cfg.settings.reports_dir).exists()

    # A real run after a dry run still reports the same jobs as new.
    real = run(cfg, now=lambda: "2026-12-31T12:05:00+00:00", sleep=lambda _: None)
    assert len(real.new_jobs) == EXPECTED_FIRST_RUN


def test_dry_run_respects_existing_database(tmp_path, fixture_server):
    cfg = load_config(make_config(tmp_path, fixture_server))
    run(cfg, now=lambda: "2026-12-31T12:00:00+00:00", sleep=lambda _: None)
    second = run(cfg, dry_run=True, now=lambda: "2026-12-31T13:00:00+00:00", sleep=lambda _: None)
    assert second.new_jobs == []


def test_one_broken_source_does_not_stop_the_others(tmp_path, fixture_server):
    broken = {
        "name": "Broken Board",
        "kind": "json",
        "url": f"{fixture_server}/does-not-exist.json",
        "url_path": "url",
    }
    cfg = load_config(make_config(tmp_path, fixture_server, sources=[broken, greenhouse_source(fixture_server)]))
    summary = run(cfg, now=lambda: "2026-12-31T12:00:00+00:00", sleep=lambda _: None)

    assert [r.source for r in summary.failed_sources] == ["Broken Board"]
    assert "HTTP 404" in summary.failed_sources[0].error
    assert len(summary.new_jobs) == 3
    digest = Path(summary.digest_path).read_text(encoding="utf-8")
    assert "Sources that failed" in digest
    assert "Broken Board" in digest

    with Store(cfg.resolve(cfg.settings.db_path)) as store:
        errors = [r for r in store.history() if r["source"] == "Broken Board"]
        assert len(errors) == 1 and "HTTP 404" in errors[0]["error"]


def test_only_one_source(tmp_path, fixture_server):
    cfg = load_config(make_config(tmp_path, fixture_server))
    summary = run(cfg, only_source="Acme Data Co (sample)", now=lambda: "2026-12-31T12:00:00+00:00", sleep=lambda _: None)
    assert len(summary.new_jobs) == 1
    assert summary.new_jobs[0].title == "Data Analyst"
    assert [r.source for r in summary.results] == ["Acme Data Co (sample)"]


def test_remoteok_list_skips_non_job_entries_and_filters_location(tmp_path, fixture_server):
    cfg = load_config(
        make_config(
            tmp_path,
            fixture_server,
            sources=[remoteok_source(fixture_server)],
        )
    )
    summary = run(cfg, now=lambda: "2026-12-31T12:00:00+00:00", sleep=lambda _: None)
    titles = {j.title for j in summary.new_jobs}
    # Help Desk Technician (Worldwide) and AI Automation Specialist (North America) pass.
    # Customer Support Specialist is US Only -> location rejected. Senior Support Engineer -> excluded.
    assert titles == {"Help Desk Technician", "AI Automation Specialist"}
    ai_job = next(j for j in summary.new_jobs if j.title == "AI Automation Specialist")
    assert ai_job.url == "https://remoteok.com/remote-jobs/remote-ai-automation-specialist-fourth-1004"
    assert ai_job.company == "Fourth Sample Co"


def test_duplicate_within_one_run_is_reported_once(tmp_path, fixture_server):
    cfg = load_config(make_config(tmp_path, fixture_server))
    summary = run(cfg, now=lambda: "2026-12-31T12:00:00+00:00", sleep=lambda _: None)
    data_jobs = [j for j in summary.new_jobs if j.title == "Data Analyst"]
    assert len(data_jobs) == 1
    acme = [r for r in summary.results if r.source == "Acme Data Co (sample)"][0]
    assert acme.matched == 2  # the page lists the same job twice
    assert acme.new_count == 1


def test_new_keyword_makes_an_old_unmatched_job_new(tmp_path, fixture_server):
    # First run: only "help desk" and "it support" are keywords -> nothing on the sample pages matches.
    cfg_path = make_config(
        tmp_path,
        fixture_server,
        include=["warehouse"],
        sources=[html_source(fixture_server)],
    )
    first = run(load_config(cfg_path), now=lambda: "2026-12-31T12:00:00+00:00", sleep=lambda _: None)
    assert first.new_jobs == []

    # Second run with the normal keywords: Data Analyst is new because unmatched jobs are not saved.
    cfg_path = make_config(
        tmp_path,
        fixture_server,
        include=["data analyst"],
        sources=[html_source(fixture_server)],
        name="config2.toml",
    )
    second = run(load_config(cfg_path), now=lambda: "2026-12-31T12:05:00+00:00", sleep=lambda _: None)
    assert [j.title for j in second.new_jobs] == ["Data Analyst"]


def test_digest_appends_on_same_day(tmp_path, fixture_server):
    cfg = load_config(make_config(tmp_path, fixture_server, sources=[greenhouse_source(fixture_server)]))
    first = run(cfg, now=lambda: "2026-12-31T12:00:00+00:00", sleep=lambda _: None)
    assert first.digest_path is not None
    # Add one new matching job to the sample data through a second source URL on the same day.
    cfg2 = load_config(make_config(tmp_path, fixture_server, sources=[remoteok_source(fixture_server)], name="other.toml", ))
    second = run(cfg2, now=lambda: "2026-12-31T18:30:00+00:00", sleep=lambda _: None)
    assert second.digest_path is not None
    digest = cfg.resolve(cfg.settings.reports_dir) / "digest-2026-12-31.md"
    text = digest.read_text(encoding="utf-8")
    assert "2026-12-31 12:00 UTC" in text
    assert "2026-12-31 18:30 UTC" in text
    assert "Help Desk Technician" in text
