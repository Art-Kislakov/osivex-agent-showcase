"""Finder eval: labelled cases on saved pages, no network.

A case (evals/finder/cases.json) is one organization: its homepage URL, the pages of its
site as HTML files in evals/finder/pages/, and the right answer (`expected`: found with
an address and role, or not_found). Pages not in the case answer 404.

Two ways to run it:

- replay (default, free, run by pytest): each case carries `replays`, model answers
  recorded from real runs or written to probe a rule (the tool calls and the finish()
  claim). The real Finder code runs them against the saved pages, so the code-side
  rules (verify_result, ownership, department push-back) are tested end to end. Every
  replay has its own `expect`, because a wrong claim must turn into not_found.
- live (`python -m osivex.finder_eval --live`, costs tokens): the real model searches
  the saved pages and is scored against `expected`. Use it when the prompt or the
  model changes; it needs ANTHROPIC_API_KEY and never opens a real site.

The W3C BAD demo is the first case (2026-12-10 cloud run); the three cities are
synthetic copies of the Stage 4 cities' structure, with made-up names and addresses:
real organizations stay out of git.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace as NS
from urllib.parse import urljoin

from osivex.contacts import CANDIDATE, FOUND, NOT_FOUND, ContactResult, FetchedPage, page_key
from osivex.finder import Finder, Limits

ROOT = Path(__file__).resolve().parent.parent / "evals" / "finder"


# ---- saved pages ------------------------------------------------------------------

class _Parser(HTMLParser):
    SKIP = {"script", "style", "noscript"}
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "table", "ul", "section"}

    def __init__(self, base: str):
        super().__init__(convert_charrefs=True)
        self.base, self.title, self.parts, self.links = base, "", [], []
        self._skip = 0
        self._in_title = False
        self._href: str | None = None
        self._link_text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        elif tag == "title":
            self._in_title = True
        elif tag == "a":
            self._href = dict(attrs).get("href")
            self._link_text = []
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag == "title":
            self._in_title = False
        elif tag == "a" and self._href is not None:
            href = self._href
            if not href.lower().startswith(("mailto:", "tel:", "javascript:", "#")):
                self.links.append((urljoin(self.base, href), " ".join(self._link_text)))
            self._href = None

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)
            if self._href is not None:
                self._link_text.append(data.strip())


def page_from_html(url: str, html: str, final_url: str = "") -> FetchedPage:
    """What the browser would report for a saved page: text, title, links."""
    p = _Parser(final_url or url)
    p.feed(html)
    text = "\n".join(" ".join(line.split()) for line in "".join(p.parts).split("\n"))
    return FetchedPage(url, final_url or url, title=" ".join(p.title.split()), status=200,
                       text="\n".join(t for t in text.split("\n") if t), html=html,
                       links=p.links)


class FixtureFetcher:
    """Serves a case's saved pages; anything else is a 404. Never touches the network."""

    def __init__(self, case: dict, root: Path = ROOT, log: list | None = None):
        self.pages = {page_key(u): spec for u, spec in case["pages"].items()}
        self.root, self.log = root, log if log is not None else []

    def fetch(self, url: str) -> FetchedPage:
        self.log.append(url)
        spec = self.pages.get(page_key(url))
        if spec is None:
            return FetchedPage(url, error="HTTP 404")
        html = (self.root / "pages" / spec["file"]).read_text(encoding="utf-8")
        return page_from_html(url, html, spec.get("final_url") or url)

    def close(self) -> None:
        pass


# ---- recorded model answers ----------------------------------------------------------

class ReplayModel:
    """Plays one replay's turns as messages.create replies (one tool call per turn)."""

    def __init__(self, turns: list[dict]):
        self.turns, self.requests = list(turns), []
        self.messages = self

    def create(self, **kw):
        self.requests.append(kw)
        if not self.turns:
            return NS(content=[NS(type="text", text="done")], stop_reason="end_turn",
                      usage=NS(input_tokens=0, output_tokens=0))
        t = self.turns.pop(0)
        block = NS(type="tool_use", id=f"r{len(self.requests)}", name=t["tool"],
                   input={k: v for k, v in t.items() if k != "tool"})
        return NS(content=[block], stop_reason="tool_use",
                  usage=NS(input_tokens=0, output_tokens=0))


# ---- running and scoring ---------------------------------------------------------------

def load_cases(root: Path = ROOT) -> list[dict]:
    return json.loads((root / "cases.json").read_text(encoding="utf-8"))["cases"]


# `expected.status` in cases.json: found (goes into To), candidate (an address on another
# domain that Art confirms by hand), not_found.
STATUSES = {"found": FOUND, "candidate": CANDIDATE, "not_found": NOT_FOUND}


def score(result: ContactResult, expect: dict) -> list[str]:
    """What is wrong with a result, as short lines; empty = pass."""
    wrong = []
    want = STATUSES[expect["status"]]
    if result.status != want:
        wrong.append(f"status {result.status}, expected {want}"
                     + (f" ({result.email})" if result.email else f" ({result.reason[:120]})"))
        return wrong
    if expect.get("reason_contains") and expect["reason_contains"] not in result.reason:
        wrong.append(f"reason {result.reason[:160]!r} lacks {expect['reason_contains']!r}")
    for flag in expect.get("flags", []):
        if flag not in result.flags:
            wrong.append(f"flag {flag} missing")
    if want in (FOUND, CANDIDATE):
        if (result.email or "") != expect["email"].lower():
            wrong.append(f"email {result.email}, expected {expect['email']}")
        if expect.get("role") and result.role != expect["role"]:
            wrong.append(f"role {result.role}, expected {expect['role']}")
        if "contact" in expect and (result.contact or "") != (expect["contact"] or ""):
            wrong.append(f"contact {result.contact!r}, expected {expect['contact']!r}")
    return wrong


def run_case(case: dict, client, root: Path = ROOT, limits: Limits | None = None
             ) -> ContactResult:
    finder = Finder(client=client, fetcher_factory=lambda: FixtureFetcher(case, root),
                    limits=limits or Limits(), log=lambda *_: None, sleep=lambda *_: None)
    return finder.find(case["org"], case["url"], case.get("segment", ""))


def run_replay(case: dict, replay: dict, root: Path = ROOT) -> ContactResult:
    return run_case(case, ReplayModel(replay["turns"]), root)


@dataclass
class Report:
    lines: list[str] = field(default_factory=list)
    failed: int = 0
    total: int = 0


def replay_all(root: Path = ROOT) -> Report:
    rep = Report()
    for case in load_cases(root):
        for replay in case.get("replays", []):
            rep.total += 1
            wrong = score(run_replay(case, replay, root), replay["expect"])
            rep.failed += bool(wrong)
            rep.lines.append(f"{'FAIL' if wrong else 'ok  '} {case['id']} / {replay['id']}"
                             + (f": {'; '.join(wrong)}" if wrong else ""))
    return rep


def live_all(root: Path = ROOT) -> Report:
    rep = Report()
    limits = Limits.from_env()
    for case in load_cases(root):
        rep.total += 1
        res = run_case(case, None, root, limits)  # Finder makes the real client
        wrong = score(res, case["expected"])
        rep.failed += bool(wrong)
        got = res.email or res.reason[:80]
        rep.lines.append(f"{'FAIL' if wrong else 'ok  '} {case['id']}: {got} "
                         f"[{res.steps} steps, {res.input_tokens + res.output_tokens} tokens]"
                         + (f" — {'; '.join(wrong)}" if wrong else ""))
    return rep


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--live", action="store_true",
                    help="ask the real model (ANTHROPIC_API_KEY, costs tokens)")
    args = ap.parse_args(argv)
    if args.live:
        from osivex.env import load_env
        load_env()
    rep = live_all() if args.live else replay_all()
    for line in rep.lines:
        print(line)
    print(f"\n{rep.total - rep.failed} of {rep.total} passed"
          + (" (live model)" if args.live else " (recorded answers)"))
    return 1 if rep.failed else 0


if __name__ == "__main__":
    sys.exit(main())
