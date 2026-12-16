"""Checker: open a site in headless Chromium, run axe-core, pick 2-3 real issues.

The homepage plus up to 2 key pages (pay, apply, forms, contact...) are checked
with the same axe setup. Violations from all pages are merged by rule, so one
problem is never listed twice; every example records the page it came from.

Ranking favours what a screen reader user trips over (unnamed links, unlabeled
fields and buttons, contrast) and skips decorative images (spacers, borders).

axe results are HINTS only. Every finding must be verified manually in ANDI
before it goes into an email.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, asdict, field
from pathlib import Path
from typing import Callable

from playwright.sync_api import sync_playwright

AXE_PATH = Path(__file__).resolve().parent.parent / "vendor" / "axe.min.js"

# Timeouts (milliseconds). A page that does not load, or an axe run that hangs,
# fails that page only; the homepage failing fails the target.
PAGE_TIMEOUT_MS = int(os.getenv("OSIVEX_PAGE_TIMEOUT_MS") or "45000")
AXE_TIMEOUT_MS = int(os.getenv("OSIVEX_AXE_TIMEOUT_MS") or "60000")
SETTLE_MS = 2500  # let late JS render before axe runs

# Honest identification: the browser's own User-Agent plus who we are. We do not
# pretend to be a regular visitor; a site that blocks us goes to manual review.
UA_SUFFIX = "OSIVEX-a11y-check (+https://osivex.com/audits)"

# Extra key-page attempts allowed beyond max_pages - 1 (for duplicates and failures).
EXTRA_ATTEMPTS = 2

# Only WCAG 2.0/2.1 A + AA rules (what Section 508 / ADA Title II reference).
WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]

IMPACT_RANK = {"critical": 0, "serious": 1, "moderate": 2, "minor": 3}

# What a city clerk or clinic manager understands immediately, and what a screen
# reader user actually trips over. Lower = better first example in a cold email.
# This is the PRIMARY sort key; axe impact only breaks ties.
PLAIN_LANGUAGE_PRIORITY = {
    "link-name": 0,         # links announced only as "link"
    "label": 1,             # form fields without a label
    "button-name": 1,       # buttons without a name
    "select-name": 1,       # dropdowns without a label
    "input-image-alt": 1,   # image buttons without text
    "color-contrast": 2,
    "image-alt": 3,         # only meaningful images count, see _is_decorative
    "frame-title": 4,
    "document-title": 4,
    "html-has-lang": 4,
    "heading-order": 5,
    "list": 6,
    "listitem": 6,
}
DEFAULT_PRIORITY = 5
ALL_DECORATIVE_PRIORITY = 9  # image-alt where every image looks decorative

# Filenames that usually mean layout decoration, not content.
DECORATIVE_NAME = re.compile(
    r"(spacer|blank|shim|pixel|border|corner|divider|separator|line|marker|"
    r"bullet|dot|transparent|clear|bg|background)[^/]*\.(gif|png)",
    re.I,
)
SMALL_PX = 10        # an image this thin (width or height) is decoration
REPEAT_THRESHOLD = 3  # same small gif/png used this many times = decoration


def _dim(html: str, attr: str) -> int | None:
    m = re.search(attr + r"""\s*=\s*["']?(\d+)""", html, re.I)
    return int(m.group(1)) if m else None


def _src(html: str) -> str:
    m = re.search(r"""src\s*=\s*["']?([^"' >]+)""", html, re.I)
    return m.group(1).rsplit("/", 1)[-1].lower() if m else ""


def _is_decorative(html: str, src_counts: dict[str, int]) -> bool:
    """Heuristic: does this <img> without alt look like layout decoration?"""
    src = _src(html)
    if DECORATIVE_NAME.search(src):
        return True
    w, h = _dim(html, "width"), _dim(html, "height")
    if any(d is not None and d <= SMALL_PX for d in (w, h)):
        return True
    if src.endswith((".gif", ".png")) and src_counts.get(src, 0) >= REPEAT_THRESHOLD:
        return True
    return False


def _meaningful_nodes(v: dict) -> tuple[list[dict], int]:
    """For image-alt, drop decorative-looking images. Returns (nodes, skipped)."""
    nodes = v.get("nodes", [])
    if v["id"] != "image-alt":
        return nodes, 0
    counts: dict[str, int] = {}
    for n in nodes:
        src = _src(n.get("html") or "")
        counts[src] = counts.get(src, 0) + 1
    keep = [n for n in nodes if not _is_decorative(n.get("html") or "", counts)]
    return keep, len(nodes) - len(keep)


@dataclass
class Finding:
    rule_id: str
    impact: str
    help: str
    help_url: str
    wcag: list[str]
    count: int  # across all checked pages, decorative images excluded
    decorative_skipped: int = 0  # image-alt only: likely decoration, not counted
    examples: list[dict] = field(default_factory=list)  # selector + html + page
    pages: list[str] = field(default_factory=list)  # pages where it was found

    @property
    def page(self) -> str:
        """The page of the first example (what the email and verify.csv point to)."""
        if self.examples and self.examples[0].get("page"):
            return self.examples[0]["page"]
        return self.pages[0] if self.pages else ""

    def to_dict(self) -> dict:
        d = asdict(self)
        d["page"] = self.page
        return d


@dataclass
class PageResult:
    url: str
    final_url: str
    title: str
    violations: int  # failed rule types on this page
    error: str | None = None  # load or axe failure (status "failed")
    status: str = "ok"  # ok | failed | blocked | duplicate
    reason: str = ""    # why the page was not checked (blocked / duplicate / failed)
    http_status: int | None = None


@dataclass
class PageLoad:
    """What the browser saw on one page. Built by the Playwright loader or by a test."""
    url: str
    final_url: str
    title: str
    http_status: int | None = None
    blocked: str | None = None  # reason from detect_block; axe was not run
    violations: list[dict] = field(default_factory=list)
    links: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class CheckResult:
    url: str
    final_url: str  # homepage after redirects
    title: str      # homepage title
    total_violations: int  # distinct failed rule types across all pages
    findings: list[Finding]  # top picks for the email
    error: str | None = None  # homepage failed: the whole check failed
    blocked: str | None = None  # homepage blocked: needs manual review in ANDI
    pages: list[PageResult] = field(default_factory=list)
    all_rules: list[dict] = field(default_factory=list)  # every merged rule, ranked
    verdict: dict | None = None  # see osivex/threshold.py

    def to_dict(self) -> dict:
        d = asdict(self)
        d["findings"] = [f.to_dict() for f in self.findings]
        return d


def _wcag_refs(tags: list[str]) -> list[str]:
    # axe tags like "wcag111" -> "1.1.1"
    refs = []
    for t in tags:
        if t.startswith("wcag") and t[4:].isdigit() and len(t) >= 7:
            digits = t[4:]
            refs.append(f"{digits[0]}.{digits[1]}.{digits[2:]}")
    return refs


def merge_violations(per_page: list[tuple[str, list[dict]]]) -> list[dict]:
    """Merge axe violations from several pages into one entry per rule.

    `per_page` is [(page_url, violations), ...] in check order (homepage first).
    Every node gets a "page" key. The same element repeated on several pages
    (same selector and same html, e.g. a header or footer link) is kept once,
    with the other pages listed in "also_on", so shared templates do not inflate
    counts. The rule keeps its most severe impact.
    """
    merged: dict[str, dict] = {}
    seen: dict[tuple, dict] = {}  # (rule, selector, html) -> node already kept
    for page_url, violations in per_page:
        for v in violations:
            m = merged.get(v["id"])
            if m is None:
                m = merged[v["id"]] = {**v, "nodes": []}
            elif IMPACT_RANK.get(v.get("impact") or "minor", 9) < \
                    IMPACT_RANK.get(m.get("impact") or "minor", 9):
                m["impact"] = v.get("impact")
            for n in v.get("nodes", []):
                key = (v["id"], tuple(map(str, n.get("target", []))), n.get("html") or "")
                if key in seen:
                    kept = seen[key]
                    if page_url != kept["page"] and page_url not in kept["also_on"]:
                        kept["also_on"].append(page_url)
                    continue
                node = {**n, "page": page_url, "also_on": []}
                seen[key] = node
                m["nodes"].append(node)
    return list(merged.values())


def pick_top(violations: list[dict], limit: int | None = 3) -> list[Finding]:
    """Rank axe violations for a cold email.

    Order: plain-language priority (links, labels/buttons, contrast, meaningful
    images) -> axe impact -> number of occurrences. Decorative images are not
    counted and never used as examples; if all images look decorative, the
    image-alt rule goes to the very end.
    """
    prepared = []
    for v in violations:
        nodes, skipped = _meaningful_nodes(v)
        if v["id"] == "image-alt" and not nodes:
            prio = ALL_DECORATIVE_PRIORITY
        else:
            prio = PLAIN_LANGUAGE_PRIORITY.get(v["id"], DEFAULT_PRIORITY)
        key = (prio, IMPACT_RANK.get(v.get("impact") or "minor", 9), -len(nodes))
        prepared.append((key, v, nodes, skipped))
    prepared.sort(key=lambda t: t[0])

    out = []
    for _, v, nodes, skipped in prepared[:limit]:
        pages = list(dict.fromkeys(
            u for n in nodes for u in [n.get("page"), *n.get("also_on", [])] if u))
        out.append(
            Finding(
                rule_id=v["id"],
                impact=v.get("impact") or "unknown",
                help=v.get("help", ""),
                help_url=v.get("helpUrl", ""),
                wcag=_wcag_refs(v.get("tags", [])),
                count=len(nodes),
                decorative_skipped=skipped,
                examples=[
                    {
                        "selector": " ".join(map(str, n.get("target", []))),
                        "html": (n.get("html") or "")[:200],
                        "page": n.get("page", ""),
                    }
                    for n in nodes[:2]
                ],
                pages=pages,
            )
        )
    return out


LINKS_JS = """() => Array.from(document.querySelectorAll('a[href]')).map(a => [
    a.href,
    (a.innerText || a.getAttribute('aria-label') || a.getAttribute('title') ||
     (a.querySelector('img[alt]') || {}).alt || '').trim()
])"""

# axe.run wrapped in a timeout: page.evaluate itself has no time limit.
AXE_RUN_JS = """async ([tags, ms]) => await Promise.race([
    axe.run(document, {runOnly: {type: 'tag', values: tags}, resultTypes: ['violations']}),
    new Promise((_, reject) => setTimeout(
        () => reject(new Error('axe timed out after ' + ms + ' ms')), ms))
])"""


def _playwright_loader(page, axe_src: str, want_links: bool):
    """Return load(url) -> PageLoad using one Playwright page.

    Links are collected on the first page only (the homepage): that is where key
    pages are discovered.
    """
    from osivex.blocks import HTML_SAMPLE, detect_block

    first = [want_links]

    def load(url: str) -> PageLoad:
        resp = page.goto(url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS)
        page.wait_for_timeout(SETTLE_MS)
        status = resp.status if resp else None
        title = page.title()
        blocked = detect_block(status, title, page.content()[:HTML_SAMPLE])
        if blocked:
            return PageLoad(url, page.url, title, status, blocked=blocked)
        # Inject via evaluate (works even where CSP blocks <script> tags).
        page.evaluate(axe_src)
        raw = page.evaluate(AXE_RUN_JS, [WCAG_TAGS, AXE_TIMEOUT_MS])
        links = page.evaluate(LINKS_JS) if first[0] else []
        first[0] = False
        return PageLoad(url, page.url, title, status,
                        violations=raw.get("violations", []), links=links)

    return load


def summarize(url: str, final_url: str, title: str, pages: list[PageResult],
              per_page: list[tuple[str, list[dict]]], limit: int = 3) -> CheckResult:
    """Merge pages, rank every rule, apply the threshold. No browser: easy to test."""
    from osivex.threshold import verdict

    merged = merge_violations(per_page)
    ranked = pick_top(merged, limit=None)
    all_rules = [{"rule_id": f.rule_id, "impact": f.impact, "count": f.count,
                  "pages": f.pages} for f in ranked]
    return CheckResult(
        url=url, final_url=final_url, title=title,
        total_violations=len(merged), findings=ranked[:limit],
        pages=pages, all_rules=all_rules, verdict=verdict(all_rules).to_dict(),
    )


def crawl(url: str, max_pages: int, load: Callable[[str], PageLoad],
          limit: int = 3) -> CheckResult:
    """Homepage plus up to `max_pages - 1` distinct key pages. No browser: `load` does I/O.

    - homepage fails to load -> `error`; homepage is a block page -> `blocked`;
      in both cases nothing is scanned and there is no verdict;
    - a key page that fails is recorded and the next candidate is tried;
    - a key page whose final URL (after redirects) was already checked is recorded
      as a duplicate and the next candidate is tried;
    - a blocked key page is recorded and discovery STOPS: we do not keep knocking
      on a site that has started blocking us.
    """
    from osivex.pages import normal_url, rank_key_pages

    try:
        home = load(url)
    except Exception as e:  # noqa: BLE001 - report any page failure
        err = str(e)[:300]
        return CheckResult(url, url, "", 0, [], error=err,
                           pages=[PageResult(url, url, "", 0, err, "failed", err)])
    if home.blocked:
        return CheckResult(url, home.final_url, home.title, 0, [], blocked=home.blocked,
                           pages=[PageResult(url, home.final_url, home.title, 0, None,
                                             "blocked", home.blocked, home.http_status)])

    pages = [PageResult(url, home.final_url, home.title, len(home.violations),
                        http_status=home.http_status)]
    per_page = [(home.final_url, home.violations)]
    checked = {normal_url(home.final_url): home.final_url}
    wanted = max_pages - 1
    attempts, budget = 0, wanted + EXTRA_ATTEMPTS
    for cand in rank_key_pages(home.final_url, home.links) if wanted > 0 else []:
        if len(per_page) - 1 >= wanted or attempts >= budget:
            break
        attempts += 1
        try:
            ld = load(cand)
        except Exception as e:  # noqa: BLE001 - a key page may fail; go on
            err = str(e)[:300]
            pages.append(PageResult(cand, cand, "", 0, err, "failed", err))
            continue
        if ld.blocked:
            pages.append(PageResult(cand, ld.final_url, ld.title, 0, None, "blocked",
                                    ld.blocked, ld.http_status))
            break
        key = normal_url(ld.final_url)
        if key in checked:
            pages.append(PageResult(cand, ld.final_url, ld.title, 0, None, "duplicate",
                                    f"same page as {checked[key]}", ld.http_status))
            continue
        checked[key] = ld.final_url
        pages.append(PageResult(cand, ld.final_url, ld.title, len(ld.violations),
                                http_status=ld.http_status))
        per_page.append((ld.final_url, ld.violations))
    return summarize(url, home.final_url, home.title, pages, per_page, limit)


def check_site(url: str, max_pages: int = 3, limit: int = 3,
               on_load: Callable[[PageLoad], None] | None = None) -> CheckResult:
    """Check the homepage plus up to `max_pages - 1` key pages in one browser.
    `on_load` sees every page load with its raw axe violations (used by the evals)."""
    if not AXE_PATH.exists():
        raise FileNotFoundError(
            f"axe-core not found at {AXE_PATH}. Run ./setup.sh first."
        )
    axe_src = AXE_PATH.read_text(encoding="utf-8")

    with sync_playwright() as p:
        # OSIVEX_CHROMIUM_PATH: optional path to an already installed Chromium
        # (e.g. in CI or sandboxes where `playwright install` is blocked).
        exe = os.getenv("OSIVEX_CHROMIUM_PATH") or None
        browser = p.chromium.launch(executable_path=exe)
        try:
            probe = browser.new_page()
            ua = probe.evaluate("navigator.userAgent")
            probe.close()
            page = browser.new_page(user_agent=f"{ua} {UA_SUFFIX}")
            page.set_default_timeout(PAGE_TIMEOUT_MS)
            load = _playwright_loader(page, axe_src, want_links=max_pages > 1)
            if on_load is not None:
                inner = load

                def load(u: str) -> PageLoad:
                    ld = inner(u)
                    on_load(ld)
                    return ld
            return crawl(url, max_pages, load, limit)
        finally:
            browser.close()


def check(url: str, limit: int = 3) -> CheckResult:
    """Homepage only (the Stage 1 behaviour)."""
    return check_site(url, max_pages=1, limit=limit)


if __name__ == "__main__":
    import sys

    print(json.dumps(check(sys.argv[1]).to_dict(), indent=2))
