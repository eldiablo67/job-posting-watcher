"""Tests for the email source (Indeed and LinkedIn job alert emails).

A fake IMAP server is used, so no test touches a real mailbox or the internet.
All sample alert emails in tests/fixtures/ are fictional.
"""

from __future__ import annotations

import imaplib
from email.message import EmailMessage
from pathlib import Path

import pytest

import jobwatch.mailbox as mailbox
from jobwatch.cli import main
from jobwatch.config import Config, ConfigError, Filters, Settings, Source, load_config
from jobwatch.errors import FetchError
from jobwatch.env import load_env_file
from jobwatch.mailbox import (
    fetch_email_jobs,
    indeed_job_url,
    linkedin_job_url,
    parse_alert_html,
)
from jobwatch.pipeline import run
from jobwatch.store import Store

FIXTURES = Path(__file__).parent / "fixtures"


def _email_source(parser: str = "indeed", **extra) -> Source:
    return Source(name=f"{parser.title()} alerts (sample)", kind="email", parser=parser, **extra)


def _cfg() -> Config:
    return Config(
        settings=Settings(timeout_seconds=5, request_delay_seconds=0),
        filters=Filters(),
        sources=[],
    )


# ---------------------------------------------------------------- URL helpers


def test_indeed_job_url_variants():
    assert indeed_job_url("https://ca.indeed.com/viewjob?jk=abc123&from=alert") == "https://indeed.com/viewjob?jk=abc123"
    assert indeed_job_url("https://www.indeed.com/rc/clk?jk=abc123&bb=xyz") == "https://indeed.com/viewjob?jk=abc123"
    assert indeed_job_url("https://www.indeed.com/q-data-jobs.html") is None
    assert indeed_job_url("https://www.linkedin.com/jobs/view/123") is None
    assert indeed_job_url("https://www.indeed.com/viewjob?jk=") is None


def test_linkedin_job_url_variants():
    assert linkedin_job_url("https://www.linkedin.com/comm/jobs/view/3912345678?trackingId=abc") == "https://linkedin.com/jobs/view/3912345678"
    assert linkedin_job_url("https://www.linkedin.com/jobs/view/senior-data-engineer-at-acme-3987654321?refId=xyz") == "https://linkedin.com/jobs/view/3987654321"
    assert linkedin_job_url("https://www.linkedin.com/jobs/search/") is None
    assert linkedin_job_url("https://www.linkedin.com/feed/") is None
    assert linkedin_job_url("https://ca.indeed.com/viewjob?jk=abc123") is None


# ---------------------------------------------------------------- HTML parsers


def test_parse_indeed_alert_html():
    html = (FIXTURES / "email_indeed_alert.html").read_text(encoding="utf-8")
    jobs = parse_alert_html(html, _email_source("indeed"))
    assert [(j.title, j.url) for j in jobs] == [
        ("Junior IT Support Technician", "https://indeed.com/viewjob?jk=abc123def456"),
        ("Senior Support Engineer", "https://indeed.com/viewjob?jk=999aaa111bbb"),
        ("Data Analyst", "https://indeed.com/viewjob?jk=777ccc"),  # title came from the link's title attribute
    ]
    assert jobs[0].source == "Indeed alerts (sample)"
    assert jobs[0].location == ""


def test_parse_linkedin_alert_html():
    html = (FIXTURES / "email_linkedin_alert.html").read_text(encoding="utf-8")
    jobs = parse_alert_html(html, _email_source("linkedin"))
    assert [(j.title, j.url) for j in jobs] == [
        ("Data Analyst", "https://linkedin.com/jobs/view/3912345678"),
        ("Senior Data Engineer", "https://linkedin.com/jobs/view/3987654321"),
        ("Help Desk Agent", "https://linkedin.com/jobs/view/3911111111"),
    ]


def test_parse_alert_html_empty_and_wrong_parser():
    assert parse_alert_html("", _email_source("indeed")) == []
    html = (FIXTURES / "email_linkedin_alert.html").read_text(encoding="utf-8")
    assert parse_alert_html(html, _email_source("indeed")) == []


# ---------------------------------------------------------------- fake IMAP


def build_message(subject: str, sender: str, html: str) -> bytes:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = "me@example.test"
    msg["Subject"] = subject
    msg.set_content("Plain text fallback: your mail app shows the HTML part.")
    msg.add_alternative(html, subtype="html")
    return bytes(msg)


INDEED_HTML = (FIXTURES / "email_indeed_alert.html").read_text(encoding="utf-8")
LINKEDIN_HTML = (FIXTURES / "email_linkedin_alert.html").read_text(encoding="utf-8")


@pytest.fixture
def fake_mailbox(monkeypatch):
    """Replace imaplib.IMAP4_SSL with a fake server holding control.messages."""
    class FakeIMAP:
        instances: list["FakeIMAP"] = []
        messages: list[bytes] = []
        password = "app-password"

        def __init__(self, host, port, timeout=None):
            self.host = host
            self.port = port
            self.timeout = timeout
            self.logged_in = False
            self.folder = None
            self.readonly = None
            self.criteria = None
            self.fetched: list[bytes] = []
            self.logged_out = False
            FakeIMAP.instances.append(self)

        def login(self, user, password):
            if password != FakeIMAP.password:
                raise imaplib.IMAP4.error("Invalid credentials")
            self.logged_in = True
            return "OK", [b"Logged in"]

        def select(self, folder, readonly=False):
            self.folder = folder
            self.readonly = readonly
            return "OK", [b"2"]

        def search(self, charset, criteria):
            self.criteria = criteria
            ids = b" ".join(str(i).encode() for i in range(1, len(FakeIMAP.messages) + 1))
            return "OK", [ids]

        def fetch(self, num, spec):
            self.fetched.append(num)
            index = int(num) - 1
            return "OK", [(b"1 (RFC822)", FakeIMAP.messages[index])]

        def logout(self):
            self.logged_out = True
            return "BYE", [b"bye"]

    FakeIMAP.instances = []
    FakeIMAP.messages = [
        build_message("New jobs for your search", "Indeed <jobalerts-noreply@indeed.com>", INDEED_HTML),
        build_message("Your job alert", "LinkedIn <jobalerts-noreply@linkedin.com>", LINKEDIN_HTML),
        build_message("Weekly newsletter", "Some Store <news@example.test>", INDEED_HTML),
    ]
    monkeypatch.setenv("JOBWATCH_IMAP_HOST", "imap.example.test")
    monkeypatch.setenv("JOBWATCH_IMAP_PORT", "993")
    monkeypatch.setenv("JOBWATCH_IMAP_USER", "me@example.test")
    monkeypatch.setenv("JOBWATCH_IMAP_PASSWORD", "app-password")
    monkeypatch.setattr(mailbox.imaplib, "IMAP4_SSL", FakeIMAP)
    return FakeIMAP


# ---------------------------------------------------------------- mailbox fetch


def test_email_source_reads_mailbox_read_only(fake_mailbox):
    logs: list[str] = []
    jobs = fetch_email_jobs(_email_source("indeed"), _cfg(), log=logs.append)

    assert [j.url for j in jobs] == [
        "https://indeed.com/viewjob?jk=abc123def456",
        "https://indeed.com/viewjob?jk=999aaa111bbb",
        "https://indeed.com/viewjob?jk=777ccc",
    ]
    conn = fake_mailbox.instances[0]
    assert conn.host == "imap.example.test"
    assert conn.logged_in is True
    assert conn.folder == "INBOX"
    assert conn.readonly is True  # messages stay unread
    assert conn.criteria == "ALL"
    assert conn.logged_out is True
    assert any("scanned 1 alert email(s)" in line for line in logs)


def test_email_source_skips_other_senders(fake_mailbox):
    jobs = fetch_email_jobs(_email_source("linkedin"), _cfg())
    assert [j.url for j in jobs] == [
        "https://linkedin.com/jobs/view/3912345678",
        "https://linkedin.com/jobs/view/3987654321",
        "https://linkedin.com/jobs/view/3911111111",
    ]


def test_email_source_subject_filter(fake_mailbox):
    jobs = fetch_email_jobs(_email_source("indeed", subject_contains="weekly newsletter"), _cfg())
    # Only the newsletter message matches the subject, but its sender is not indeed.com.
    assert jobs == []


def test_email_source_from_contains_override(fake_mailbox):
    jobs = fetch_email_jobs(_email_source("indeed", from_contains="nobody.test"), _cfg())
    assert jobs == []


def test_email_source_unread_only_and_folder(fake_mailbox):
    fetch_email_jobs(_email_source("linkedin", folder="Job Alerts", unread_only=True), _cfg())
    conn = fake_mailbox.instances[0]
    assert conn.folder == "Job Alerts"
    assert conn.criteria == "(UNSEEN)"


def test_email_source_max_messages_limits_scan(monkeypatch, fake_mailbox):
    fake_mailbox.messages = [
        build_message("Older alert", "jobs@indeed.com", (FIXTURES / "email_linkedin_alert.html").read_text(encoding="utf-8")),
        build_message("Newest alert", "jobs@indeed.com", INDEED_HTML),
    ]
    # Newest message first: one scanned message, the older one is not read.
    jobs = fetch_email_jobs(_email_source("indeed", max_messages=1), _cfg())
    assert jobs and all(j.url.startswith("https://indeed.com/") for j in jobs)


def test_email_source_missing_env_raises(monkeypatch):
    monkeypatch.delenv("JOBWATCH_IMAP_USER", raising=False)
    monkeypatch.delenv("JOBWATCH_IMAP_PASSWORD", raising=False)
    with pytest.raises(FetchError, match="JOBWATCH_IMAP_USER"):
        fetch_email_jobs(_email_source("indeed"), _cfg())


def test_email_source_login_failure_is_clear(fake_mailbox, monkeypatch):
    monkeypatch.setenv("JOBWATCH_IMAP_PASSWORD", "wrong-password")
    with pytest.raises(FetchError, match="login failed"):
        fetch_email_jobs(_email_source("indeed"), _cfg())
    assert fake_mailbox.instances[0].logged_out is True


# ---------------------------------------------------------------- config checks


def test_email_source_config_requires_parser(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(
        '[settings]\nrequest_delay_seconds = 0\n\n'
        '[[sources]]\nname = "Mail"\nkind = "email"\n',
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="parser"):
        load_config(path)


# ---------------------------------------------------------------- pipeline + CLI


def _write_email_config(tmp_path: Path, parser: str = "indeed") -> Path:
    sender = "linkedin.com" if parser == "linkedin" else "indeed.com"
    path = tmp_path / "config.toml"
    path.write_text(
        "[settings]\n"
        'db_path = "data/jobs.db"\n'
        'reports_dir = "reports"\n'
        "request_delay_seconds = 0\n"
        "timeout_seconds = 5\n"
        "\n[filters]\n"
        'include = ["support", "data analyst", "help desk", "senior"]\n'
        'exclude = ["senior"]\n'
        'locations = ["canada", "ontario", "toronto"]\n'
        "\n[[sources]]\n"
        f'name = "{parser.title()} alerts"\n'
        'kind = "email"\n'
        f'parser = "{parser}"\n'
        f'from_contains = "{sender}"\n',
        encoding="utf-8",
    )
    return path


def test_pipeline_with_email_source_end_to_end(tmp_path, fake_mailbox, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cfg = load_config(_write_email_config(tmp_path, "indeed"))
    first = run(cfg, now=lambda: "2026-12-31T12:00:00+00:00", sleep=lambda _: None)
    assert first.failed_sources == []
    # "Senior Support Engineer" is excluded by the "senior" word.
    assert [j.title for j in first.new_jobs] == [
        "Junior IT Support Technician",
        "Data Analyst",
    ]
    assert Path(first.digest_path).read_text(encoding="utf-8").count("indeed.com/viewjob?jk=") == 2

    second = run(cfg, now=lambda: "2026-12-31T13:00:00+00:00", sleep=lambda _: None)
    assert second.new_jobs == []
    with Store(cfg.resolve(cfg.settings.db_path)) as store:
        assert len(store.list_jobs()) == 2


def test_cli_email_source_without_env_exits_3(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("JOBWATCH_IMAP_USER", raising=False)
    monkeypatch.delenv("JOBWATCH_IMAP_PASSWORD", raising=False)
    cfg_path = _write_email_config(tmp_path, "linkedin")
    code = main(["--config", str(cfg_path), "run"])
    out = capsys.readouterr()
    assert code == 3
    assert "JOBWATCH_IMAP_USER" in out.out


def test_cli_loads_dotenv_file(tmp_path, capsys, monkeypatch, fake_mailbox):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("JOBWATCH_IMAP_USER", raising=False)
    monkeypatch.delenv("JOBWATCH_IMAP_PASSWORD", raising=False)
    (tmp_path / ".env").write_text(
        "JOBWATCH_IMAP_USER=from-file@example.test\nJOBWATCH_IMAP_PASSWORD=app-password\n",
        encoding="utf-8",
    )
    cfg_path = _write_email_config(tmp_path, "indeed")
    code = main(["--config", str(cfg_path), "run"])
    out = capsys.readouterr().out
    assert code == 0
    assert "New 2 job(s)" in out


def test_load_env_file_does_not_override_real_env(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBWATCH_IMAP_USER", "real@example.test")
    env_file = tmp_path / ".env"
    env_file.write_text("# comment\nJOBWATCH_IMAP_USER=file@example.test\nEMPTY=\n", encoding="utf-8")
    assert load_env_file(env_file) is True
    import os

    assert os.environ["JOBWATCH_IMAP_USER"] == "real@example.test"
    assert load_env_file(tmp_path / "missing.env") is False
