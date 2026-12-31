"""Shared error types."""


class FetchError(Exception):
    """A source could not be fetched or parsed."""


class BrowserUnavailable(Exception):
    """Playwright or its browser is not installed."""
