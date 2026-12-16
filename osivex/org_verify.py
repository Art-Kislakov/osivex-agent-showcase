"""Website verification for the org finder (Stage 6), plus platform / overlay detection.

A URL from a source (osivex/org_sources.py) is accepted only if
  1. the page loads (honest User-Agent, osivex/fetcher.py) and is not a block page
     (osivex/blocks.py, the same check the checker uses), and
  2. the page identifies that organization: its name is in the <title>, og:site_name /
     application-name, an <h1>, the <header> / banner, or the logo's alt text.
     Cities also need a type word there (City, Town, Village, FL, Florida) unless the
     domain is the city's own in the .gov registry; school districts need "school".
  3. a redirect to another domain is accepted only to a .gov domain (or another of the
     organization's .gov registry domains); any other redirect goes to manual review.
Otherwise: needs_manual with the reason. Nothing is guessed: no other URL is tried
than the ones the sources published.

The same page load gives the platform (cms) and an accessibility overlay, if any. An
overlay does not change the site's code: a neutral talking point, never a finding.

Pure functions over a FetchedPage-like object (url, final_url, title, status, html,
blocked, error), so tests use plain objects.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser

from osivex.org_sources import Candidate, host, words

# Reasons written to the tracker (`reason` column) for needs_manual rows.
NO_URL = "no_url_in_source"
BLOCKED = "blocked"
LOAD_FAILED = "load_failed"
NAME_NOT_ON_PAGE = "name_not_on_page"
REDIRECT_OFF_DOMAIN = "redirect_off_domain"

# Platforms, most specific first: (name, markers in the lowercased HTML).
CMS_MARKERS: list[tuple[str, tuple[str, ...]]] = [
    ("CivicPlus", ("civicplus", "civicengage", "/documentcenter/")),
    ("Granicus", ("granicus", "govaccess", "vision internet", "visioninternet")),
    ("Revize", ("revize",)),
    ("Finalsite", ("finalsite",)),
    ("Apptegy", ("apptegy", "thrillshare")),
    ("Edlio", ("edlio",)),
    ("Blackboard", ("schoolwires", "blackboard web community")),
    ("Drupal", ("drupal-settings-json", "/sites/default/files/", 'content="drupal')),
    ("WordPress", ("/wp-content/", "/wp-includes/")),
    ("Squarespace", ("static1.squarespace.com", "squarespace-cdn")),
    ("Wix", ("static.wixstatic.com", "wix.com website builder")),
]
OVERLAY_MARKERS: list[tuple[str, tuple[str, ...]]] = [
    ("AudioEye", ("audioeye.com", "audioeye")),
    ("UserWay", ("userway.org", "cdn.userway")),
    ("accessiBe", ("acsbapp.com", "accessibe.com", "acsb.js")),
    ("EqualWeb", ("equalweb.com", "nagishli")),
    ("Recite Me", ("reciteme.com",)),
    ("Eye-Able", ("eye-able.com", "eye-able-cdn")),
    ("Equally AI", ("equally.ai",)),
]
PLATFORM_NOTES = {"CivicPlus": "check mega-menu keyboard"}


def detect(html: str | None, markers: list[tuple[str, tuple[str, ...]]]) -> str:
    """The first platform whose marker is in the HTML ('' when none)."""
    h = (html or "").lower()
    return next((name for name, ms in markers if any(m in h for m in ms)), "")


def detect_cms(html: str | None) -> str:
    return detect(html, CMS_MARKERS)


def detect_overlay(html: str | None) -> str:
    return detect(html, OVERLAY_MARKERS)


class _Identity(HTMLParser):
    """Collects the places where a site names itself."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._title = self._h1 = self._header = 0

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "title":
            self._title += 1
        elif tag == "h1":
            self._h1 += 1
        elif tag == "header" or a.get("role") == "banner":
            self._header += 1
        elif tag == "meta" and (a.get("property") or a.get("name") or "").lower() in (
                "og:site_name", "application-name", "og:title"):
            self.parts.append(a.get("content", ""))
        elif tag == "img":
            hint = " ".join((a.get("alt", ""), a.get("src", ""), a.get("class", ""),
                             a.get("id", ""))).lower()
            if self._header or "logo" in hint or "seal" in hint:
                self.parts.append(a.get("alt", ""))

    def handle_endtag(self, tag):
        if tag == "title" and self._title:
            self._title -= 1
        elif tag == "h1" and self._h1:
            self._h1 -= 1
        elif tag == "header" and self._header:
            self._header -= 1

    def handle_data(self, data):
        if self._title or self._h1 or self._header:
            self.parts.append(data)


def identity_text(title: str | None, html: str | None) -> str:
    """Normalized words of everything the page uses to name itself."""
    p = _Identity()
    try:
        p.feed(html or "")
        p.close()
    except Exception:  # noqa: BLE001 - broken HTML: use what was collected
        pass
    return words(" ".join([title or "", *p.parts])[:20000])


def _has(text: str, phrase: str) -> bool:
    return bool(phrase) and f" {phrase} " in f" {text} "


GENERIC_CLINIC_WORDS = {"health", "healthcare", "center", "centers", "community", "family",
                        "medical", "care", "clinic", "clinics", "services", "of", "the",
                        "and", "florida", "fl", "county", "rural", "primary", "wellness",
                        "network", "system", "association", "for", "south", "north",
                        "central", "inc", "corp"}


def names_org(c: Candidate, ident: str, url_host: str) -> bool:
    """Does the page's identity text name this candidate?"""
    if c.segment == "Clinic":
        core = c.match[0] if c.match else ""
        if _has(ident, core):
            return True
        distinct = [w for w in core.split() if w not in GENERIC_CLINIC_WORDS]
        return bool(distinct) and all(_has(ident, w) for w in distinct)
    for other in c.exclude:  # 'west palm beach' is not the Town of Palm Beach
        ident = f" {ident} ".replace(f" {other} ", " | ").strip()
    if not any(_has(ident, m) for m in c.match):
        return False
    if c.required_word and not re.search(rf"\b{c.required_word}", ident):
        return False
    if c.kind_words and url_host not in c.registry_hosts:
        return any(_has(ident, w) for w in c.kind_words)
    return True


@dataclass
class Verdict:
    ok: bool
    url: str            # the URL to store: the final URL when accepted, else the source URL
    reason: str = ""    # needs_manual reason ('' when ok)
    source: str = ""    # where the URL came from
    cms: str = ""
    overlay: str = ""

    @property
    def notes(self) -> str:
        return PLATFORM_NOTES.get(self.cms, "")


def _redirect_ok(c: Candidate, start: str, final: str) -> bool:
    if not final or final == start:
        return True
    return final.endswith(".gov") or final in c.registry_hosts


def verify_page(c: Candidate, url: str, source: str, page) -> Verdict:
    """Check one fetched page against the candidate."""
    start = host(url)
    if getattr(page, "error", None):
        return Verdict(False, url, f"{LOAD_FAILED}: {page.error}", source)
    if getattr(page, "blocked", None):
        return Verdict(False, url, f"{BLOCKED}: {page.blocked}", source)
    status = getattr(page, "status", None)
    if status is not None and status >= 400:
        return Verdict(False, url, f"{LOAD_FAILED}: HTTP {status}", source)
    final_url = getattr(page, "final_url", "") or url
    final = host(final_url)
    html = getattr(page, "html", "") or ""
    cms, overlay = detect_cms(html), detect_overlay(html)
    if not _redirect_ok(c, start, final):
        return Verdict(False, url, f"{REDIRECT_OFF_DOMAIN}: {start} -> {final}", source,
                       cms, overlay)
    ident = identity_text(getattr(page, "title", ""), html)
    if not names_org(c, ident, final):
        seen = (getattr(page, "title", "") or "").strip()[:80]
        return Verdict(False, url, f"{NAME_NOT_ON_PAGE} (title: {seen!r})", source,
                       cms, overlay)
    return Verdict(True, final_url, "", source, cms, overlay)


def verify(c: Candidate, fetch) -> Verdict:
    """Try the candidate's source URLs in order; the first page that passes wins.
    No URL at all, or none passing: needs_manual with every reason seen."""
    if not c.urls:
        return Verdict(False, "", NO_URL, c.data_source)
    reasons = []
    first: Verdict | None = None
    for url, source in c.urls:
        v = verify_page(c, url, source, fetch(url))
        if v.ok:
            return v
        first = first or v
        reasons.append(f"{host(url)}: {v.reason}")
    assert first is not None
    first.reason = "; ".join(reasons)
    return first
