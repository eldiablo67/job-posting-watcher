"""URL cleanup so one job has one key."""

from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# Query parameters that never change which job a link points to.
TRACKING_PARAMS = {
    "gh_src",
    "ref",
    "referrer",
    "source",
    "gclid",
    "fbclid",
    "mc_cid",
    "mc_eid",
    "lever-source",
    "lever-origin",
}


def canonicalize_url(url: str) -> str:
    """Return a stable form of a job URL.

    - lowercases scheme and host, drops a leading "www."
    - drops the fragment
    - drops tracking query parameters (utm_*, gh_src, ...)
    - sorts the remaining query parameters
    - drops a trailing slash on the path
    """
    parts = urlsplit(url.strip())
    if not parts.scheme or not parts.netloc:
        return url.strip()

    host = parts.netloc.lower()
    if host.startswith("www."):
        host = host[4:]

    path = parts.path.rstrip("/") or "/"

    kept = []
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        low = key.lower()
        if low in TRACKING_PARAMS or low.startswith("utm_"):
            continue
        kept.append((key, value))
    kept.sort()

    return urlunsplit((parts.scheme.lower(), host, path, urlencode(kept), ""))
