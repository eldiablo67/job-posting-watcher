from jobwatch.models import Job
from jobwatch.store import Store, load_known_urls


def make_job(url: str, title: str = "Junior IT Support Technician", company: str = "Northwind") -> Job:
    return Job(source="s", company=company, title=title, url=url, location="Toronto, ON", matched_keyword="junior")


def test_insert_is_new_once(tmp_path):
    with Store(tmp_path / "jobs.db") as store:
        assert store.insert_job(make_job("https://e.test/1"), "2026-12-31T10:00:00+00:00") is True
        assert store.insert_job(make_job("https://e.test/1"), "2026-12-31T11:00:00+00:00") is False
        assert store.known_urls() == {"https://e.test/1"}
        rows = store.list_jobs()
        assert len(rows) == 1
        assert rows[0]["first_seen"] == "2026-12-31T10:00:00+00:00"
        assert rows[0]["matched_keyword"] == "junior"


def test_touch_updates_last_seen_only(tmp_path):
    with Store(tmp_path / "jobs.db") as store:
        store.insert_job(make_job("https://e.test/1"), "2026-12-30T10:00:00+00:00")
        store.touch_job("https://e.test/1", "2026-12-31T10:00:00+00:00")
        row = store.list_jobs()[0]
        assert row["first_seen"] == "2026-12-30T10:00:00+00:00"
        assert row["last_seen"] == "2026-12-31T10:00:00+00:00"
        assert len(store.list_jobs()) == 1


def test_list_filters_and_limit(tmp_path):
    with Store(tmp_path / "jobs.db") as store:
        store.insert_job(make_job("https://e.test/1", "Junior IT Support Technician", "Northwind"), "2026-12-31T10:00:00+00:00")
        store.insert_job(make_job("https://e.test/2", "Data Analyst", "Acme"), "2026-12-31T10:01:00+00:00")
        assert [r["url"] for r in store.list_jobs(company="acme")] == ["https://e.test/2"]
        assert [r["url"] for r in store.list_jobs(keyword="support")] == ["https://e.test/1"]
        assert len(store.list_jobs(limit=1)) == 1


def test_record_run_and_history(tmp_path):
    with Store(tmp_path / "jobs.db") as store:
        store.record_run("A", "2026-12-31T10:00:00+00:00", "2026-12-31T10:00:02+00:00", 10, 3, 1, None)
        store.record_run("B", "2026-12-31T10:00:03+00:00", "2026-12-31T10:00:04+00:00", 0, 0, 0, "HTTP 500")
        history = store.history()
        assert [r["source"] for r in history] == ["B", "A"]
        assert history[0]["error"] == "HTTP 500"
        assert history[1]["new"] == 1


def test_load_known_urls_does_not_create_db(tmp_path):
    db = tmp_path / "missing.db"
    assert load_known_urls(db) == set()
    assert not db.exists()

    with Store(db) as store:
        store.insert_job(make_job("https://e.test/1"), "2026-12-31T10:00:00+00:00")
    assert load_known_urls(db) == {"https://e.test/1"}
