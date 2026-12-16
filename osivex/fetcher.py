"""Browser for the contact finder: one page at a time, honest User-Agent, block detection.

The finder never talks to Playwright directly: it gets a `fetch(url) -> FetchedPage`
object, so tests use a dict of fake pages. Same-site rules and the page cache live in
osivex/finder.py; this module only loads pages.

A new browser is started per target and closed after it: the checker opens its own
Playwright for each target, and two sync Playwright instances must not run at once.
"""
from __future__ import annotations

import os

from osivex.blocks import HTML_SAMPLE, detect_block
from osivex.contacts import FetchedPage

PAGE_TIMEOUT_MS = int(os.getenv("OSIVEX_PAGE_TIMEOUT_MS") or "45000")
SETTLE_MS = 1500  # let late JS fill in staff lists and decode protected addresses


class PlaywrightFetcher:
    """`fresh_page=True` (org finder): a new tab for every URL. One site's late JS
    redirect must not interrupt the next site's load (seen in the first dry run:
    "navigation interrupted by another navigation to <previous site>")."""

    def __init__(self, timeout_ms: int = PAGE_TIMEOUT_MS, fresh_page: bool = False):
        self.timeout_ms = timeout_ms
        self.fresh_page = fresh_page
        self._pw = self._browser = self._page = None
        self._ua = ""

    def _start(self) -> None:
        from playwright.sync_api import sync_playwright

        from osivex.checker import UA_SUFFIX
        self._pw = sync_playwright().start()
        exe = os.getenv("OSIVEX_CHROMIUM_PATH") or None
        self._browser = self._pw.chromium.launch(executable_path=exe)
        probe = self._browser.new_page()
        ua = probe.evaluate("navigator.userAgent")
        probe.close()
        self._ua = f"{ua} {UA_SUFFIX}"
        self._new_page()

    def _new_page(self) -> None:
        if self._page is not None:
            try:
                self._page.close()
            except Exception:  # noqa: BLE001 - a crashed tab is replaced anyway
                pass
        self._page = self._browser.new_page(user_agent=self._ua)
        self._page.set_default_timeout(self.timeout_ms)

    def fetch(self, url: str) -> FetchedPage:
        from osivex.checker import LINKS_JS
        if self._page is None:
            self._start()
        elif self.fresh_page:
            self._new_page()
        page = self._page
        try:
            resp = page.goto(url, wait_until="domcontentloaded", timeout=self.timeout_ms)
            page.wait_for_timeout(SETTLE_MS)
            status = resp.status if resp else None
            title = page.title()
            html = page.content()
            blocked = detect_block(status, title, html[:HTML_SAMPLE])
            if blocked:
                return FetchedPage(url, page.url, title, status, blocked=blocked)
            text = page.inner_text("body")
            links = [(h, t) for h, t in page.evaluate(LINKS_JS)]
            return FetchedPage(url, page.url, title, status, text=text, html=html,
                               links=links)
        except Exception as e:  # noqa: BLE001 - one page failing is a tool error
            return FetchedPage(url, error=str(e).splitlines()[0][:200])

    def close(self) -> None:
        try:
            if self._browser is not None:
                self._browser.close()
        finally:
            if self._pw is not None:
                self._pw.stop()
            self._pw = self._browser = self._page = None
