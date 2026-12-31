"""Read job-alert emails (Indeed, LinkedIn) from an IMAP mailbox.

No website is scraped. The user turns on job alerts on Indeed and LinkedIn.
Those sites send the alerts by email. This module reads the user's own
mailbox (read-only), takes the job links out of the alert emails, and
returns normal Job records for the pipeline.
"""

from __future__ import annotations

import email
import imaplib
import os
import re
from email.utils import parseaddr
from typing import Callable
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup

from .config import Config, Source
from .errors import FetchError
from .models import Job
from .urls import canonicalize_url

DEFAULT_SENDER = {"indeed": "indeed.com", "linkedin": "linkedin.com"}

# Anchor text that is a button, not a job title.
GENERIC_ANCHOR_TEXT = {
    "view",
    "view job",
    "view jobs",
    "view posting",
    "view job posting",
    "apply",
    "apply now",
    "see job",
    "see more jobs",
    "see all jobs",
    "open",
    "read more",
    "unsubscribe",
    "manage alerts",
    "manage job alerts",
}

INDEED_JK = re.compile(r"[?&]jk=([a-z0-9]+)", re.IGNORECASE)
LINKEDIN_JOB = re.compile(r"linkedin\.com/(?:comm/)?jobs/view/(?:[^/?#]*?-)?(\d+)", re.IGNORECASE)


def _clean(text: str) -> str:
    return " ".join(text.split())


def indeed_job_url(href: str) -> str | None:
    """Return one clean Indeed job URL for a link, or None if it is not a job link."""
    parts = urlsplit(href.strip())
    host = (parts.hostname or "").lower()
    if "indeed." not in host:
        return None
    jk = (parse_qs(parts.query).get("jk") or [""])[0]
    if not jk:
        match = INDEED_JK.search(href)
        jk = match.group(1) if match else ""
    if not jk or not re.fullmatch(r"[A-Za-z0-9]+", jk):
        return None
    # The job key (jk) is the same on every country domain, so one key per job.
    return canonicalize_url(f"https://www.indeed.com/viewjob?jk={jk}")


def linkedin_job_url(href: str) -> str | None:
    """Return one clean LinkedIn job URL for a link, or None if it is not a job link."""
    match = LINKEDIN_JOB.search(href.strip())
    if not match:
        return None
    return canonicalize_url(f"https://www.linkedin.com/jobs/view/{match.group(1)}")


def _job_from_link(href: str, text: str, title_attr: str, source: Source) -> Job | None:
    parser = source.parser.lower()
    if parser == "indeed":
        url = indeed_job_url(href)
    elif parser == "linkedin":
        url = linkedin_job_url(href)
    else:
        return None
    if not url:
        return None

    lines = [_clean(line) for line in text.splitlines() if _clean(line)]
    title = lines[0] if lines else ""
    if not title or title.lower() in GENERIC_ANCHOR_TEXT:
        title = _clean(title_attr)
    if not title or title.lower() in GENERIC_ANCHOR_TEXT:
        return None
    if len(title) > 200:
        title = title[:200].rstrip()

    return Job(
        source=source.name,
        company=source.name,
        title=title,
        url=url,
        location="",  # alert emails do not give a reliable location field
        posted="",
    )


def parse_alert_html(html: str, source: Source) -> list[Job]:
    """Pull job links out of an alert email's HTML part."""
    if not html:
        return []
    soup = BeautifulSoup(html, "html.parser")
    jobs: list[Job] = []
    seen: set[str] = set()

    for anchor in soup.find_all("a", href=True):
        href = anchor.get("href") or ""
        text = anchor.get_text("\n", strip=True)
        job = _job_from_link(href, text, str(anchor.get("title") or ""), source)
        if job is None or job.url in seen:
            continue
        seen.add(job.url)
        jobs.append(job)
    return jobs


def _matches_source(msg: email.message.Message, source: Source) -> bool:
    wanted_sender = (source.from_contains or DEFAULT_SENDER.get(source.parser.lower(), "")).lower()
    if wanted_sender:
        sender = parseaddr(msg.get("From", ""))[1].lower()
        if wanted_sender not in sender:
            return False
    if source.subject_contains:
        subject = str(msg.get("Subject", "")).lower()
        if source.subject_contains.lower() not in subject:
            return False
    return True


def _decode_part(part: email.message.Message) -> str:
    payload = part.get_payload(decode=True) or b""
    charset = part.get_content_charset() or "utf-8"
    try:
        return payload.decode(charset, errors="replace")
    except LookupError:
        return payload.decode("utf-8", errors="replace")


def message_bodies(msg: email.message.Message) -> tuple[str, str]:
    """Return (html, plain_text) for an email message."""
    html, text = "", ""
    if msg.is_multipart():
        for part in msg.walk():
            if part.is_multipart():
                continue
            disposition = str(part.get("Content-Disposition", "")).lower()
            if "attachment" in disposition:
                continue
            ctype = part.get_content_type()
            if ctype == "text/html" and not html:
                html = _decode_part(part)
            elif ctype == "text/plain" and not text:
                text = _decode_part(part)
    else:
        ctype = msg.get_content_type()
        if ctype == "text/html":
            html = _decode_part(msg)
        else:
            text = _decode_part(msg)
    return html, text


def _imap_settings() -> tuple[str, int, str, str]:
    host = os.environ.get("JOBWATCH_IMAP_HOST", "imap.gmail.com").strip() or "imap.gmail.com"
    user = os.environ.get("JOBWATCH_IMAP_USER", "").strip()
    password = os.environ.get("JOBWATCH_IMAP_PASSWORD", "")
    try:
        port = int(os.environ.get("JOBWATCH_IMAP_PORT", "993") or 993)
    except ValueError as exc:
        raise FetchError("JOBWATCH_IMAP_PORT must be a number") from exc
    if not user or not password:
        raise FetchError(
            "email source needs JOBWATCH_IMAP_USER and JOBWATCH_IMAP_PASSWORD. "
            "Copy .env.example to .env and fill it in."
        )
    return host, port, user, password


def fetch_email_jobs(
    source: Source,
    cfg: Config,
    *,
    log: Callable[[str], None] = lambda _msg: None,
) -> list[Job]:
    """Read recent alert emails from the mailbox and return their job links.

    The mailbox is opened read-only, so messages stay unread.
    Raises FetchError on connection, login or mailbox errors.
    """
    host, port, user, password = _imap_settings()
    try:
        imap = imaplib.IMAP4_SSL(host, port, timeout=cfg.settings.timeout_seconds)
    except Exception as exc:
        raise FetchError(f"cannot connect to mailbox {host}:{port}: {exc}") from exc

    try:
        try:
            imap.login(user, password)
        except imaplib.IMAP4.error as exc:
            raise FetchError(
                "mailbox login failed. Check JOBWATCH_IMAP_USER and JOBWATCH_IMAP_PASSWORD "
                "(use a Gmail app password, not your normal password)."
            ) from exc

        folder = source.folder or "INBOX"
        typ, _ = imap.select(folder, readonly=True)
        if typ != "OK":
            raise FetchError(f"cannot open mail folder '{folder}'")

        criteria = "(UNSEEN)" if source.unread_only else "ALL"
        typ, data = imap.search(None, criteria)
        if typ != "OK":
            raise FetchError("mailbox search failed")
        ids = (data[0] or b"").split()
        if source.max_messages > 0:
            ids = ids[-source.max_messages:]

        jobs: list[Job] = []
        seen: set[str] = set()
        scanned = 0
        for num in reversed(ids):  # newest first
            typ, msg_data = imap.fetch(num, "(RFC822)")
            if typ != "OK" or not msg_data:
                continue
            raw = next((part[1] for part in msg_data if isinstance(part, tuple)), None)
            if not raw:
                continue
            msg = email.message_from_bytes(raw)
            if not _matches_source(msg, source):
                continue
            scanned += 1
            html, _text = message_bodies(msg)
            found = parse_alert_html(html, source)
            for job in found:
                if job.url in seen:
                    continue
                seen.add(job.url)
                jobs.append(job)

        log(f"  ({source.name}: scanned {scanned} alert email(s), {len(jobs)} job link(s))")
        return jobs
    finally:
        try:
            imap.logout()
        except Exception:
            pass
