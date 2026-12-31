"""Fetch a source and turn it into Job records.

Three fetch paths:
  - JSON API (kind = "json")
  - server-rendered HTML (kind = "html", mode = "http" or "auto")
  - JavaScript-rendered HTML via Playwright (mode = "browser", or "auto" fallback)
"""

from __future__ import annotations

import json
import time
from typing import Any, Callable
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from .config import Config, Source
from .models import Job
from .urls import canonicalize_url


class FetchError(Exception):
    """A source could not be fetched or parsed."""


class BrowserUnavailable(Exception):
    """Playwright or its browser is not installed."""


def _clean(text: str) -> str:
    return " ".join(text.split())


def get_path(data: Any, path: str) -> Any:
    """Read a dot path like 'location.name' from JSON data. Empty path = root."""
    if not path:
        return data
    current = data
    for key in path.split("."):
        if isinstance(current, dict):
            current = current.get(key)
        elif isinstance(current, list) and key.isdigit():
            idx = int(key)
            current = current[idx] if 0 <= idx < len(current) else None
        else:
            return None
        if current is None:
            return None
    return current


def fetch_text(
    url: str,
    *,
    timeout: float = 20.0,
    user_agent: str = "JobPostingWatcher/1.0",
    retries: int = 2,
    backoff: float = 0.8,
    session: requests.Session | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> str:
    """GET a URL as text. Retries on network errors and 5xx responses."""
    sess = session or requests.Session()
    headers = {"User-Agent": user_agent, "Accept": "application/json, text/html;q=0.9, */*;q=0.5"}
    last_error = "unknown error"
    attempts = max(0, retries) + 1

    for attempt in range(attempts):
        try:
            resp = sess.get(url, headers=headers, timeout=timeout)
        except requests.RequestException as exc:
            last_error = f"{type(exc).__name__}: {exc}"
        else:
            if resp.status_code < 400:
                return resp.text
            last_error = f"HTTP {resp.status_code}"
            if resp.status_code < 500:
                break  # 4xx will not get better by retrying
        if attempt < attempts - 1:
            sleep(backoff * (attempt + 1))

    raise FetchError(f"GET {url} failed: {last_error}")


def parse_json_jobs(data: Any, source: Source) -> list[Job]:
    """Turn a JSON API response into jobs using the field paths in the config."""
    items = get_path(data, source.jobs_path)
    if not isinstance(items, list):
        where = f"'{source.jobs_path}'" if source.jobs_path else "the root"
        raise FetchError(f"expected a list of jobs at {where}")

    jobs: list[Job] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        title = get_path(item, source.title_path)
        url = get_path(item, source.url_path)
        if not isinstance(title, str) or not title.strip():
            continue
        if not isinstance(url, str) or not url.strip():
            continue
        location = get_path(item, source.location_path) if source.location_path else ""
        company = get_path(item, source.company_path) if source.company_path else ""
        posted = get_path(item, source.posted_path) if source.posted_path else ""
        jobs.append(
            Job(
                source=source.name,
                company=_clean(str(company)) if company else source.name,
                title=_clean(title),
                url=canonicalize_url(url),
                location=_clean(str(location)) if location else "",
                posted=_clean(str(posted)) if posted else "",
            )
        )
    return jobs


def parse_html_jobs(html: str, source: Source) -> list[Job]:
    """Turn a career page into jobs using CSS selectors from the config."""
    soup = BeautifulSoup(html, "html.parser")
    jobs: list[Job] = []

    for card in soup.select(source.item_selector):
        title_el = card.select_one(source.title_selector)
        if title_el is None:
            continue
        title = _clean(title_el.get_text(" ", strip=True))
        if not title:
            continue

        link_el = card.select_one(source.link_selector) if source.link_selector else title_el
        href = link_el.get("href") if link_el is not None else None
        if not href and title_el.name == "a":
            href = title_el.get("href")
        if not href or not isinstance(href, str):
            continue

        location_el = card.select_one(source.location_selector) if source.location_selector else None
        company_el = card.select_one(source.company_selector) if source.company_selector else None
        posted_el = card.select_one(source.posted_selector) if source.posted_selector else None

        jobs.append(
            Job(
                source=source.name,
                company=_clean(company_el.get_text(" ", strip=True)) if company_el else source.name,
                title=title,
                url=canonicalize_url(urljoin(source.url, href.strip())),
                location=_clean(location_el.get_text(" ", strip=True)) if location_el else "",
                posted=_clean(posted_el.get_text(" ", strip=True)) if posted_el else "",
            )
        )
    return jobs


def fetch_html_browser(
    url: str,
    *,
    wait_selector: str = "",
    timeout_ms: int = 20000,
    user_agent: str = "JobPostingWatcher/1.0",
) -> str:
    """Open a URL in headless Chromium (Playwright) and return the final HTML."""
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # ImportError or broken install
        raise BrowserUnavailable(
            "Playwright is not installed. Run: pip install playwright && playwright install chromium"
        ) from exc

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(user_agent=user_agent)
                page.goto(url, timeout=timeout_ms, wait_until="domcontentloaded")
                if wait_selector:
                    page.wait_for_selector(wait_selector, timeout=timeout_ms)
                else:
                    page.wait_for_load_state("networkidle", timeout=timeout_ms)
                return page.content()
            finally:
                browser.close()
    except BrowserUnavailable:
        raise
    except Exception as exc:
        raise FetchError(f"browser fetch of {url} failed: {exc}") from exc


def fetch_source(
    source: Source,
    cfg: Config,
    *,
    http_only: bool = False,
    log: Callable[[str], None] = lambda _msg: None,
    session: requests.Session | None = None,
) -> list[Job]:
    """Fetch and parse one source. Raises FetchError on failure."""
    s = cfg.settings
    if source.mode == "http":
        http_only = True  # explicit choice in the config

    if source.kind == "json":
        text = fetch_text(
            source.url,
            timeout=s.timeout_seconds,
            user_agent=s.user_agent,
            retries=s.retries,
            backoff=s.retry_backoff_seconds,
            session=session,
        )
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise FetchError(f"JSON parse error: {exc}") from exc
        return parse_json_jobs(data, source)

    # HTML source
    def via_browser(reason: str) -> list[Job]:
        html = fetch_html_browser(
            source.url,
            wait_selector=source.wait_selector,
            timeout_ms=int(s.timeout_seconds * 1000),
            user_agent=s.user_agent,
        )
        jobs = parse_html_jobs(html, source)
        log(f"  ({source.name}: used browser {reason}, {len(jobs)} job cards)")
        return jobs

    if source.mode == "browser":
        if http_only:
            raise FetchError("source needs a browser, but --http-only was set")
        return via_browser("by config")

    html = fetch_text(
        source.url,
        timeout=s.timeout_seconds,
        user_agent=s.user_agent,
        retries=s.retries,
        backoff=s.retry_backoff_seconds,
        session=session,
    )
    jobs = parse_html_jobs(html, source)
    if jobs:
        return jobs

    # No cards in the plain HTML. Maybe the page builds its list with JavaScript.
    if source.mode == "auto" and not http_only:
        try:
            return via_browser("fallback: no cards in plain HTML")
        except BrowserUnavailable as exc:
            log(f"  ({source.name}: plain HTML had no job cards; browser fallback skipped: {exc})")
    return jobs
