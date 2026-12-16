"""crawl(): homepage + key pages with a fake loader. No browser, no network.

Covers the failure modes seen in the 2026-12-07 batch: a blocked homepage
(city A), Cloudflare key pages (city B) and two links that redirect to
the same page (city C, a CivicPlus site).
"""
from osivex.blocks import detect_block
from osivex.checker import PageLoad, crawl

HOME = "https://x.gov/"
LINK = [{"id": "link-name", "impact": "serious", "help": "Links", "helpUrl": "",
         "tags": ["wcag2a", "wcag244"], "nodes": [{"html": "<a>", "target": ["#a"]}]}]
LABEL = [{"id": "label", "impact": "critical", "help": "Labels", "helpUrl": "",
          "tags": ["wcag2a", "wcag412"], "nodes": [{"html": "<input>", "target": ["#q"]}]}]
LINKS = [("https://x.gov/pay", "Pay your bill"), ("https://x.gov/m/directory", "Contact us"),
         ("https://x.gov/directory.aspx", "Contact directory"),
         ("https://x.gov/forms", "Forms")]


def page(url, title="Page", status=200, violations=(), final=None, links=()):
    final = final or url
    blocked = detect_block(status, title, "")
    return PageLoad(url, final, title, status, blocked=blocked,
                    violations=[] if blocked else list(violations), links=list(links))


def loader(pages: dict, calls: list | None = None):
    def load(url):
        if calls is not None:
            calls.append(url)
        p = pages[url]
        if isinstance(p, Exception):
            raise p
        return p
    return load


def test_blocked_homepage_scans_nothing():
    calls = []
    r = crawl(HOME, 3, loader({HOME: page(HOME, "Access Denied", 403)}, calls))
    assert r.blocked and "Access Denied" in r.blocked
    assert r.findings == [] and r.verdict is None and r.error is None
    assert calls == [HOME]
    assert r.pages[0].status == "blocked"


def test_homepage_load_failure_is_an_error():
    r = crawl(HOME, 3, loader({HOME: TimeoutError("Timeout 45000ms exceeded")}))
    assert "Timeout" in r.error and r.blocked is None
    assert r.pages[0].status == "failed"


def test_cloudflare_key_page_is_recorded_and_discovery_stops():
    calls = []
    pages = {HOME: page(HOME, "Home", violations=LINK, links=LINKS),
             "https://x.gov/pay": page("https://x.gov/pay", "Attention Required! | Cloudflare",
                                       403)}
    r = crawl(HOME, 3, loader(pages, calls))
    assert calls == [HOME, "https://x.gov/pay"]  # no more knocking after a block
    assert [p.status for p in r.pages] == ["ok", "blocked"]
    assert "Cloudflare" in r.pages[1].reason
    assert r.verdict is not None  # the homepage was still checked


def test_duplicate_final_url_is_skipped_and_next_candidate_taken():
    pages = {
        HOME: page(HOME, "Home", violations=LINK, links=LINKS),
        "https://x.gov/pay": page("https://x.gov/pay", "Pay", violations=LABEL),
        "https://x.gov/m/directory": page("https://x.gov/m/directory", "Directory"),
        "https://x.gov/directory.aspx": page("https://x.gov/directory.aspx", "Directory",
                                             final="https://x.gov/m/directory"),
        "https://x.gov/forms": page("https://x.gov/forms", "Forms"),
    }
    # pay and both directory links; max_pages 4 -> 3 distinct key pages wanted
    r = crawl(HOME, 4, loader(pages))
    statuses = [(p.url, p.status) for p in r.pages]
    assert ("https://x.gov/directory.aspx", "duplicate") in statuses
    ok = [p.final_url for p in r.pages if p.status == "ok"]
    assert len(ok) == len(set(ok)) == 4  # homepage + 3 distinct key pages
    dup = next(p for p in r.pages if p.status == "duplicate")
    assert "same page as https://x.gov/m/directory" in dup.reason


def test_homepage_redirect_target_counts_as_checked():
    links = [("https://x.gov/home", "Contact")]
    pages = {"https://x.gov": page("https://x.gov", "Home", final=HOME, links=links),
             "https://x.gov/home": page("https://x.gov/home", "Home", final=HOME)}
    r = crawl("https://x.gov", 2, loader(pages))
    assert [p.status for p in r.pages] == ["ok", "duplicate"]


def test_failed_key_page_is_recorded_and_next_one_tried():
    pages = {HOME: page(HOME, "Home", links=LINKS),
             "https://x.gov/pay": TimeoutError("axe timed out after 60000 ms"),
             "https://x.gov/m/directory": page("https://x.gov/m/directory", "Directory",
                                               violations=LABEL)}
    r = crawl(HOME, 2, loader(pages))
    assert [p.status for p in r.pages] == ["ok", "failed", "ok"]
    assert "axe timed out" in r.pages[1].error
    assert [f.rule_id for f in r.findings] == ["label"]


def test_attempts_are_capped():
    calls = []
    pages = {HOME: page(HOME, "Home", links=LINKS)}
    pages.update({u: RuntimeError("down") for u, _ in LINKS})
    crawl(HOME, 2, loader(pages, calls))
    assert len(calls) == 1 + 1 + 2  # homepage, 1 wanted, 2 extra attempts
