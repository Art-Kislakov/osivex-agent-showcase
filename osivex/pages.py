"""Key-page discovery: which same-site links matter most to residents and patients.

Pure functions only (no browser): the checker collects (href, text) pairs from the
homepage and passes them here. This keeps discovery easy to test and to tune.
"""
from __future__ import annotations

import re
from urllib.parse import urldefrag, urlparse

# Keyword -> weight. Matched against the link text and the URL path, case-insensitive.
# Higher = more likely to be a page a resident or patient must be able to use.
KEYWORDS: dict[str, int] = {
    "pay": 10, "payment": 10, "bill": 9, "utility": 8,
    "apply": 9, "application": 8, "enroll": 9, "registration": 8, "register": 7,
    "appointment": 10, "schedule": 7, "book": 6,
    "form": 8, "forms": 8, "request": 7, "report a": 7, "permit": 8, "license": 6,
    "patient": 8, "portal": 6,
    "contact": 9, "contacts": 9, "contact us": 10,
    "survey": 7, "ticket": 6, "tickets": 6,
    "services": 6, "online services": 9,
}

# Never worth an accessibility check from a cold-email point of view.
SKIP_SCHEMES = ("mailto:", "tel:", "javascript:", "sms:", "fax:", "data:")
SKIP_EXT = re.compile(
    r"\.(pdf|docx?|xlsx?|pptx?|zip|jpe?g|png|gif|svg|mp[34]|mov|ics|csv|txt|xml)$", re.I
)
SKIP_WORDS = re.compile(r"\b(log\s?in|sign\s?in|logout|sign\s?out|login)\b", re.I)


def _host(url: str) -> str:
    h = (urlparse(url).hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


def same_site(url: str, home_url: str) -> bool:
    """Same host, ignoring a leading "www."."""
    return bool(_host(url)) and _host(url) == _host(home_url)


def _scope(home_url: str) -> str:
    """The homepage's folder: "/" for most sites, "/demos/bad/before/" for a sub-site."""
    path = urlparse(home_url).path or "/"
    return path if path.endswith("/") else path.rsplit("/", 1)[0] + "/"


def in_scope(url: str, home_url: str) -> bool:
    """Same site and inside the homepage's folder."""
    return same_site(url, home_url) and (urlparse(url).path or "/").startswith(_scope(home_url))


def _normal(url: str) -> str:
    url = urldefrag(url)[0]
    p = urlparse(url)
    path = p.path.rstrip("/") or "/"
    q = f"?{p.query}" if p.query else ""
    return f"{_host(url)}{path}{q}".lower()


def score(href: str, text: str) -> int:
    """Sum of keyword weights found in the link text and URL path (each keyword once)."""
    words = f"{text} {urlparse(href).path.replace('-', ' ').replace('_', ' ').replace('/', ' ')}"
    words = words.lower()
    return sum(w for k, w in KEYWORDS.items() if re.search(rf"\b{re.escape(k)}\b", words))


def normal_url(url: str) -> str:
    """Comparable form of a URL: no scheme, no "www.", no fragment, no trailing slash."""
    return _normal(url)


def pick_key_pages(home_url: str, links: list[tuple[str, str]], max_extra: int = 2) -> list[str]:
    """Return up to `max_extra` same-site URLs most likely to matter, best first."""
    if max_extra <= 0:
        return []
    return rank_key_pages(home_url, links)[:max_extra]


def rank_key_pages(home_url: str, links: list[tuple[str, str]]) -> list[str]:
    """Every candidate key page, best first.

    `links` holds (absolute href, visible text) pairs from the homepage. Links that
    score 0 are ignored, so a site with no obvious key pages gets only its homepage.
    Ties keep homepage order. When the homepage lives in a sub-folder, only pages
    inside that folder are considered. The checker walks this list and takes the next
    candidate when one turns out to be blocked or a duplicate after redirects.
    """
    seen = {_normal(home_url)}
    scored: list[tuple[int, int, str]] = []
    for i, (href, text) in enumerate(links):
        href = (href or "").strip()
        text = " ".join((text or "").split())
        if not href or href.lower().startswith(SKIP_SCHEMES):
            continue
        if urlparse(href).scheme not in ("http", "https"):
            continue
        if not in_scope(href, home_url) or SKIP_EXT.search(urlparse(href).path):
            continue
        if SKIP_WORDS.search(text) or SKIP_WORDS.search(urlparse(href).path.replace("-", " ")):
            continue
        key = _normal(href)
        if key in seen:
            continue
        seen.add(key)
        s = score(href, text)
        if s > 0:
            scored.append((-s, i, urldefrag(href)[0]))
    scored.sort()
    return [u for _, _, u in scored]
