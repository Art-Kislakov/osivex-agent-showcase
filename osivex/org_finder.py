"""Org finder (Stage 6): new Florida organizations for the tracker, status To research.

    sources (osivex/org_sources.py)  ->  candidates
    dedup against every tracker row  ->  never re-add a known organization
    priority + region                ->  Palm Beach, Broward, Miami-Dade first
    verification (osivex/org_verify.py)  ->  To research, or needs_manual with a reason

Dedup: a candidate is known when its normalized name or any of its source domains
(and, after verification, the final domain) is already in the sheet, whatever that
row's status: Closed, Do not contact, Test and needs_manual rows are never added
again. The sheet is the memory: a candidate that went to needs_manual once is not
checked again; Art fixes the row (url, status To research) by hand.

Order (Art, 2026-12-14): region first, then segment, then population:
  region   Palm Beach (099), Broward (011), Miami-Dade (086); then the rest of Florida
           (OSIVEX_ORG_REGION: south-fl = that order, the default; south-fl-only;
           statewide = no region preference)
  segment  cities 50k+ (2027 ADA date), smaller cities, counties, school districts,
           clinics
  then     population, largest first; then name.

Limits per run: OSIVEX_ORG_FINDER_DAILY (default 10) new To research rows, and
OSIVEX_ORG_FINDER_MAX_CHECKS (default 30) candidates verified (page loads), so a
run of failing sites cannot fill the sheet with needs_manual rows.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Callable, Iterable

from osivex.org_sources import Candidate, host, words
from osivex.org_verify import Verdict, verify
from osivex.tracker import TO_RESEARCH

DAILY_ENV, CHECKS_ENV, REGION_ENV = ("OSIVEX_ORG_FINDER_DAILY", "OSIVEX_ORG_FINDER_MAX_CHECKS",
                                     "OSIVEX_ORG_REGION")
SOUTH_FL = {"099": "Palm Beach", "011": "Broward", "086": "Miami-Dade"}
REGIONS = ("south-fl", "south-fl-only", "statewide")
NEEDS_MANUAL = "needs_manual"


@dataclass
class OrgFinderConfig:
    daily: int = 10
    max_checks: int = 30
    region: str = "south-fl"

    @classmethod
    def from_env(cls, env: dict | None = None, log: Callable[[str], None] = print):
        env = os.environ if env is None else env
        c = cls()
        for name, attr in ((DAILY_ENV, "daily"), (CHECKS_ENV, "max_checks")):
            raw = (env.get(name) or "").strip()
            if not raw:
                continue
            if raw.isdigit():
                setattr(c, attr, int(raw))
            else:
                log(f"WARNING: {name}={raw!r} is not a whole number >= 0; "
                    f"using {getattr(c, attr)}")
        raw = (env.get(REGION_ENV) or "").strip().lower()
        if raw:
            if raw in REGIONS:
                c.region = raw
            else:
                log(f"WARNING: {REGION_ENV}={raw!r} is not one of {', '.join(REGIONS)}; "
                    f"using {c.region}")
        return c


# ---- dedup ----------------------------------------------------------------------------

_DROP_KEY = {"city", "town", "village", "of", "the", "fl", "florida", "inc", "incorporated",
             "llc", "corp", "corporation", "co"}


def dedup_key(name: str | None) -> str:
    """'City of Harbor Point' == 'Harbor Point' == 'HARBOR POINT, FL' -> 'harborpoint'.
    'county', 'school', 'district' are kept: Palm Beach (town) != Palm Beach County."""
    return "".join(w for w in words(name).split() if w not in _DROP_KEY)


@dataclass
class Known:
    names: set[str] = field(default_factory=set)
    hosts: set[str] = field(default_factory=set)

    @classmethod
    def from_rows(cls, rows: Iterable[dict]) -> "Known":
        k = cls()
        for r in rows:
            k.add(r.get("org"), r.get("url"))
        return k

    def add(self, name: str | None, url: str | None) -> None:
        if dedup_key(name):
            self.names.add(dedup_key(name))
        if host(url):
            self.hosts.add(host(url))

    def why(self, c: Candidate) -> str:
        """Why the candidate is already known ('' if it is new)."""
        if dedup_key(c.org) in self.names:
            return "name already in the tracker"
        for u, _ in c.urls:
            if host(u) in self.hosts:
                return f"domain {host(u)} already in the tracker"
        return ""


# ---- order -----------------------------------------------------------------------------

SEGMENT_RANK = {"City": 1, "County": 2, "School district": 3, "Clinic": 4}


def priority(c: Candidate, region: str = "south-fl") -> tuple:
    tier = 0 if region == "statewide" or c.county in SOUTH_FL else 1
    seg = SEGMENT_RANK.get(c.segment, 9)
    if c.segment == "City" and (c.population or 0) >= 50_000:
        seg = 0
    return (tier, seg, -(c.population or 0), c.org.lower())


def ordered(cands: Iterable[Candidate], region: str = "south-fl") -> list[Candidate]:
    cs = [c for c in cands if region != "south-fl-only" or c.county in SOUTH_FL]
    return sorted(cs, key=lambda c: priority(c, region))


# ---- result ----------------------------------------------------------------------------

@dataclass
class Found:
    candidate: Candidate
    verdict: Verdict

    @property
    def ok(self) -> bool:
        return self.verdict.ok

    def row(self, today: str) -> dict:
        c, v = self.candidate, self.verdict
        src = f"{c.data_source}; URL: {v.source}" if v.source and v.url else c.data_source
        row = {"org": c.org, "url": v.url, "track": "Direct", "segment": c.segment,
               "population": c.population_bucket, "status": TO_RESEARCH if v.ok else
               NEEDS_MANUAL, "cms": v.cms, "overlay": v.overlay, "source": src,
               "verified": today if v.ok else "", "reason": "" if v.ok else v.reason[:300]}
        if v.notes:
            row["_new_row_notes"] = v.notes
        return row

    def event(self, timestamp: str) -> dict:
        c, v = self.candidate, self.verdict
        bits = [c.segment, c.population_bucket or "", f"{c.county_name}" if c.county_name else "",
                f"URL from {v.source}" if v.source and v.url else "",
                f"cms {v.cms}" if v.cms else "", f"overlay {v.overlay}" if v.overlay else ""]
        details = ", ".join(b for b in bits if b)
        if not v.ok:
            details = f"{details}; {v.reason}"
        return {"timestamp": timestamp, "org": c.org, "url": v.url,
                "event": "org_added" if v.ok else "org_needs_manual", "details": details[:500]}

    def line(self) -> str:
        c, v = self.candidate, self.verdict
        pop = f"{c.population:,}" if c.population is not None else "-"
        tail = (f"{v.url} [{v.source}]" + (f" cms={v.cms}" if v.cms else "")
                + (f" overlay={v.overlay}" if v.overlay else "")) if v.ok else \
            f"needs_manual: {v.reason[:160]}"
        return f"{c.segment:<15} {c.org[:40]:<40} {pop:>10}  {c.county_name[:18]:<18} {tail}"


@dataclass
class OrgFinderResult:
    found: list[Found] = field(default_factory=list)
    known: int = 0
    stopped: str = ""

    @property
    def added(self) -> list[Found]:
        return [f for f in self.found if f.ok]

    @property
    def manual(self) -> list[Found]:
        return [f for f in self.found if not f.ok]

    def rows(self, today: str) -> list[dict]:
        return [f.row(today) for f in self.found]

    def describe(self) -> str:
        return (f"Org finder: {len(self.added)} added (To research), {len(self.manual)} "
                f"needs_manual, {self.known} already in the tracker skipped"
                + (f"; stopped: {self.stopped}" if self.stopped else ""))


def find_orgs(rows: list[dict], candidates: Iterable[Candidate], fetch,
              cfg: OrgFinderConfig | None = None,
              log: Callable[[str], None] = print) -> OrgFinderResult:
    """Pick and verify new organizations. Writes nothing: `record` does."""
    cfg = cfg or OrgFinderConfig()
    known = Known.from_rows(rows)
    res = OrgFinderResult()
    checks = 0
    for c in ordered(candidates, cfg.region):
        if len(res.added) >= cfg.daily:
            res.stopped = f"{DAILY_ENV}={cfg.daily} reached"
            break
        if checks >= cfg.max_checks:
            res.stopped = f"{CHECKS_ENV}={cfg.max_checks} reached"
            break
        why = known.why(c)
        if why:
            res.known += 1
            continue
        checks += 1
        v = verify(c, fetch)
        if v.ok and host(v.url) in known.hosts:  # redirected onto a site already tracked
            res.known += 1
            log(f"  {c.org}: {host(v.url)} is already in the tracker; skipped")
            continue
        f = Found(c, v)
        res.found.append(f)
        log("  " + f.line())
        known.add(c.org, v.url)
        for u, _ in c.urls:
            known.add(None, u)
    return res


def record(tracker, res: OrgFinderResult, today: str, timestamp: str) -> None:
    """Queue the new rows and their events (flushed by the caller)."""
    for f in res.found:
        tracker.record(f.row(today), f.event(timestamp))


def load_candidates(fetch_bytes=None, log: Callable[[str], None] = print) -> list[Candidate]:
    """Candidates from data/fl/ plus the live .gov registry (fallback: the copy)."""
    from osivex import org_sources as src
    data = src.load_snapshot()
    data["dotgov"] = src.live_dotgov(fetch_bytes or src.http_get, log=log)
    return src.build_candidates(data)


def page_fetcher():
    """The finder's browser (honest User-Agent, block detection). Close it after use."""
    from osivex.fetcher import PlaywrightFetcher
    return PlaywrightFetcher(fresh_page=True)


ORG_CSV = "org-finder.csv"


class OrgStep:
    """One org finder run, for `run.py --find-orgs` and the `--daily` step.

    run(rows) picks and verifies new organizations, queues them in the tracker (not in
    a dry run), writes out/org-finder.csv and returns the new rows as the sheet will
    hold them (so `--daily` researches the To research ones in the same run)."""

    def __init__(self, tracker, cfg: OrgFinderConfig | None = None, *, dry_run: bool = False,
                 candidates: Callable | None = None, fetcher: Callable | None = None,
                 today: str | None = None, now: Callable[[], str] | None = None,
                 log: Callable[[str], None] = print):
        from osivex.tracker import now_iso
        self.tracker = tracker
        self.cfg = cfg or OrgFinderConfig.from_env(log=log)
        self.dry_run = dry_run
        self.candidates = candidates or (lambda: load_candidates(log=log))
        self.fetcher = fetcher or page_fetcher
        self.now = now or now_iso
        self.today = today
        self.log = log
        self.result: OrgFinderResult | None = None
        self.off = ""

    def run(self, rows: list[dict]) -> list[dict]:
        from osivex import output
        from osivex.tracker import merge_org
        if self.cfg.daily <= 0:
            self.off = f"{DAILY_ENV}=0"
            return []
        today = self.today or self.now()[:10]
        cands = self.candidates()
        self.log(f"  {len(cands)} candidates from data/fl/; {len(rows)} tracker rows; "
                 f"region {self.cfg.region}; up to {self.cfg.daily} new")
        f = self.fetcher()
        try:
            self.result = find_orgs(rows, cands, f.fetch, self.cfg, self.log)
        finally:
            f.close()
        lines = csv_lines(self.result, today)
        if lines:
            from osivex.org_sources import write_csv
            output.OUT.mkdir(parents=True, exist_ok=True)
            write_csv(output.OUT / ORG_CSV, CSV_COLUMNS, lines)
        if self.dry_run:
            return []
        record(self.tracker, self.result, today, self.now())
        return [merge_org(None, r, self.now()) for r in self.result.rows(today)]

    def describe(self) -> str:
        if self.off:
            return f"Org finder: off ({self.off})"
        if self.result is None:
            return "Org finder: not run"
        return ("Dry run (nothing written). " if self.dry_run else "") + self.result.describe()


def strip_private(row: dict) -> dict:
    return {k: v for k, v in row.items() if not k.startswith("_")}


_SAFE = re.compile(r"[\r\n]+")


CSV_COLUMNS = ["org", "url", "track", "segment", "population", "status", "cms", "overlay",
               "notes", "source", "verified", "reason"]


def csv_lines(res: OrgFinderResult, today: str) -> list[dict]:
    """Rows for out/org-finder.csv (a copy of what was or would be added)."""
    out = []
    for r in res.rows(today):
        r = {**strip_private(r), "notes": r.get("_new_row_notes", "")}
        out.append({c: _SAFE.sub(" ", str(r.get(c) or "")) for c in CSV_COLUMNS})
    return out
