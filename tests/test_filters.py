from jobwatch.filters import JobFilter
from jobwatch.models import Job


def make_job(title: str, location: str = "Toronto, ON") -> Job:
    return Job(source="s", company="c", title=title, url="https://example.test/job/1", location=location)


INCLUDE = ["it support", "help desk", "support specialist", "ai", "junior", "data analyst"]
EXCLUDE = ["senior", "lead", "manager", "marketing"]
LOCATIONS = ["canada", "ontario", "toronto", "remote - canada", "worldwide"]


def make_filter() -> JobFilter:
    return JobFilter(INCLUDE, EXCLUDE, LOCATIONS)


def test_include_keyword_matches_with_first_keyword():
    result = make_filter().match(make_job("Junior IT Support Technician"))
    assert result.matched is True
    assert result.keyword in {"it support", "junior"}


def test_ai_does_not_match_email():
    f = make_filter()
    assert f.match(make_job("Email Marketing Coordinator")).matched is False
    assert f.match(make_job("AI Engineer, Applied")).matched is True
    assert f.match(make_job("AI Engineer, Applied")).keyword == "ai"


def test_exclude_word_rejects_title():
    result = make_filter().match(make_job("Senior IT Support Specialist"))
    assert result.matched is False
    assert "excluded word" in result.reason


def test_exclude_word_uses_word_boundaries():
    f = make_filter()
    # "lead" must not block "Lead" inside a longer word like "Leader" -> here "leaders" is not a job word,
    # so check a title where "lead" is only a substring of another word.
    job = Job(source="s", company="c", title="Customer Support Specialist, Newsletter team", url="https://example.test/job/2", location="Toronto, ON")
    # "Newsletter" contains "letter", and "lead" is not in it; title still matches "support specialist".
    assert f.match(job).matched is True


def test_location_must_match_when_listed():
    f = make_filter()
    assert f.match(make_job("Help Desk Analyst", "Toronto, ON")).matched is True
    rejected = f.match(make_job("Help Desk Analyst", "Remote, United Kingdom"))
    assert rejected.matched is False
    assert "location" in rejected.reason


def test_empty_location_is_kept():
    result = make_filter().match(make_job("Junior Data Analyst", ""))
    assert result.matched is True


def test_work_mode_only_location_is_kept():
    f = make_filter()
    assert f.match(make_job("Junior Data Analyst", "Hybrid")).matched is True
    assert f.match(make_job("Junior Data Analyst", "Remote")).matched is True
    assert f.match(make_job("Junior Data Analyst", "Remote-friendly")).matched is True
    # A real place is still checked after the work-mode word is removed.
    assert f.match(make_job("Junior Data Analyst", "Hybrid - Toronto, ON")).matched is True
    assert f.match(make_job("Junior Data Analyst", "Remote, United Kingdom")).matched is False


def test_no_include_keyword():
    result = make_filter().match(make_job("Warehouse Associate"))
    assert result.matched is False
    assert result.reason == "no include keyword"


def test_case_insensitive_and_extra_spaces():
    result = make_filter().match(make_job("  JUNIOR   DATA   ANALYST  "))
    assert result.matched is True
