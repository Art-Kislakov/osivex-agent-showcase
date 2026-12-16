"""Recognize pages that block automated access (bot protection, challenges, 403).

Playwright does not raise on a block page: it loads like any other page, and axe
would happily scan "Access Denied" as if it were the city's website. Every page the
checker opens goes through `detect_block` first.

We never try to get past a block (no stealth plugins, no captcha solving, no
proxies, no evasive retries). A blocked page is reported and goes to the manual
review queue for ANDI.

Pure function: easy to test and to extend when a new kind of block page shows up.
"""
from __future__ import annotations

import re

# HTTP statuses that mean "you are not allowed in", not "the page is broken".
BLOCK_STATUSES = {401: "HTTP 401", 403: "HTTP 403", 429: "HTTP 429 (rate limited)"}

# Titles of known block / challenge pages, matched case-insensitively.
BLOCK_TITLES = [
    (re.compile(r"^\s*access denied\b", re.I), "Access Denied page"),
    (re.compile(r"attention required!?\s*\|\s*cloudflare", re.I), "Cloudflare challenge"),
    (re.compile(r"^\s*just a moment\.{0,3}\s*$", re.I), "Cloudflare challenge"),
    (re.compile(r"^\s*pardon our interruption", re.I), "bot protection page"),
    (re.compile(r"^\s*request rejected\s*$", re.I), "Request Rejected page"),
    (re.compile(r"^\s*(403 )?forbidden\s*$", re.I), "Forbidden page"),
    (re.compile(r"^\s*are you a (human|robot)\??\s*$", re.I), "human check"),
]

# Markers in the page HTML that only challenge pages carry. Deliberately narrow:
# a normal contact form with reCAPTCHA is a real page and must NOT be flagged.
BLOCK_MARKERS = [
    ("/cdn-cgi/challenge-platform/", "Cloudflare challenge"),
    ("cf-chl-", "Cloudflare challenge"),
    ("_incapsula_resource", "Incapsula bot protection"),
    ("px-captcha", "PerimeterX bot protection"),
    ("/_sec/cp_challenge/", "Akamai bot protection"),
]

# 503 is ambiguous (maintenance or a challenge): only a block with a marker or title.
HTML_SAMPLE = 20000  # characters of HTML worth looking at


def detect_block(status: int | None, title: str | None, html: str | None) -> str | None:
    """Return a short reason if this page is a block page, else None."""
    t = (title or "").strip()
    for pat, reason in BLOCK_TITLES:
        if pat.search(t):
            return f"{reason} (title: {t[:60]!r})"
    head = (html or "")[:HTML_SAMPLE].lower()
    for marker, reason in BLOCK_MARKERS:
        if marker in head:
            return reason
    if status in BLOCK_STATUSES:
        return BLOCK_STATUSES[status]
    return None
