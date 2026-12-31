"""Load and check config.toml."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path


class ConfigError(Exception):
    """The config file is missing a required setting or has a bad value."""


@dataclass
class Settings:
    db_path: str = "data/jobs.db"
    reports_dir: str = "reports"
    request_delay_seconds: float = 1.0
    timeout_seconds: float = 20.0
    retries: int = 2
    retry_backoff_seconds: float = 0.8
    user_agent: str = "JobPostingWatcher/1.0"


@dataclass
class Filters:
    include: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    locations: list[str] = field(default_factory=list)


@dataclass
class Source:
    name: str
    kind: str  # "json", "html", "rss" or "email"
    url: str = ""
    mode: str = "http"  # "http", "browser" or "auto" (html only)
    # JSON sources
    jobs_path: str = ""
    title_path: str = "title"
    url_path: str = "url"
    location_path: str = ""
    company_path: str = ""
    posted_path: str = ""
    # HTML sources
    item_selector: str = ""
    title_selector: str = ""
    link_selector: str = ""
    location_selector: str = ""
    company_selector: str = ""
    posted_selector: str = ""
    # Browser sources
    wait_selector: str = ""
    # Email sources (job alert emails, read over IMAP)
    parser: str = ""  # "indeed" or "linkedin"
    folder: str = "INBOX"
    from_contains: str = ""
    subject_contains: str = ""
    max_messages: int = 40
    unread_only: bool = False


@dataclass
class Config:
    settings: Settings
    filters: Filters
    sources: list[Source]
    path: Path = Path("config.toml")

    def resolve(self, value: str) -> Path:
        """Paths in the config are relative to the config file's folder."""
        p = Path(value)
        return p if p.is_absolute() else self.path.parent / p


def _require(source: dict, key: str, where: str) -> str:
    value = source.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{where}: missing required setting '{key}'")
    return value.strip()


def _source_from_dict(raw: dict, index: int) -> Source:
    where = f"sources[{index}]"
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: must be a table")
    name = _require(raw, "name", where)
    where = f"source '{name}'"
    kind = _require(raw, "kind", where).lower()
    if kind not in {"json", "html", "rss", "email"}:
        raise ConfigError(f"{where}: kind must be 'json', 'html', 'rss' or 'email'")
    if kind == "email":
        url = str(raw.get("url", "")).strip()
    else:
        url = _require(raw, "url", where)
        if not url.startswith(("http://", "https://", "file://")):
            raise ConfigError(f"{where}: url must start with http://, https:// or file://")

    source = Source(
        name=name,
        kind=kind,
        url=url,
        mode=str(raw.get("mode", "http")).lower(),
        jobs_path=str(raw.get("jobs_path", "")),
        title_path=str(raw.get("title_path", "title")),
        url_path=str(raw.get("url_path", "url")),
        location_path=str(raw.get("location_path", "")),
        company_path=str(raw.get("company_path", "")),
        posted_path=str(raw.get("posted_path", "")),
        item_selector=str(raw.get("item_selector", "")),
        title_selector=str(raw.get("title_selector", "")),
        link_selector=str(raw.get("link_selector", "")),
        location_selector=str(raw.get("location_selector", "")),
        company_selector=str(raw.get("company_selector", "")),
        posted_selector=str(raw.get("posted_selector", "")),
        wait_selector=str(raw.get("wait_selector", "")),
        parser=str(raw.get("parser", "")).lower(),
        folder=str(raw.get("folder", "INBOX")),
        from_contains=str(raw.get("from_contains", "")),
        subject_contains=str(raw.get("subject_contains", "")),
        max_messages=int(raw.get("max_messages", 40)),
        unread_only=bool(raw.get("unread_only", False)),
    )

    if source.mode not in {"http", "browser", "auto"}:
        raise ConfigError(f"{where}: mode must be 'http', 'browser' or 'auto'")
    if kind == "html" and (not source.item_selector or not source.title_selector):
        raise ConfigError(f"{where}: html source needs 'item_selector' and 'title_selector'")
    if kind == "json" and not source.url_path:
        raise ConfigError(f"{where}: json source needs 'url_path'")
    if kind == "email":
        if source.parser not in {"indeed", "linkedin"}:
            raise ConfigError(f"{where}: email source needs 'parser' set to 'indeed' or 'linkedin'")
        if source.max_messages < 1:
            raise ConfigError(f"{where}: max_messages must be 1 or more")
        if not source.folder.strip():
            raise ConfigError(f"{where}: folder must not be empty")
    return source


def load_config(path: str | Path) -> Config:
    path = Path(path)
    if not path.is_file():
        raise ConfigError(f"config file not found: {path}")
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"bad TOML in {path}: {exc}") from exc

    raw_settings = raw.get("settings", {})
    settings = Settings(
        db_path=str(raw_settings.get("db_path", Settings.db_path)),
        reports_dir=str(raw_settings.get("reports_dir", Settings.reports_dir)),
        request_delay_seconds=float(raw_settings.get("request_delay_seconds", 1.0)),
        timeout_seconds=float(raw_settings.get("timeout_seconds", 20.0)),
        retries=int(raw_settings.get("retries", 2)),
        retry_backoff_seconds=float(raw_settings.get("retry_backoff_seconds", 0.8)),
        user_agent=str(raw_settings.get("user_agent", Settings.user_agent)),
    )
    if settings.request_delay_seconds < 0 or settings.timeout_seconds <= 0:
        raise ConfigError("settings: request_delay_seconds must be >= 0 and timeout_seconds > 0")

    raw_filters = raw.get("filters", {})
    filters = Filters(
        include=[str(x) for x in raw_filters.get("include", [])],
        exclude=[str(x) for x in raw_filters.get("exclude", [])],
        locations=[str(x) for x in raw_filters.get("locations", [])],
    )

    raw_sources = raw.get("sources", [])
    if not isinstance(raw_sources, list) or not raw_sources:
        raise ConfigError("config needs at least one [[sources]] entry")
    sources = [_source_from_dict(item, i) for i, item in enumerate(raw_sources)]

    names = [s.name for s in sources]
    if len(set(names)) != len(names):
        raise ConfigError("source names must be unique")

    return Config(settings=settings, filters=filters, sources=sources, path=path)
