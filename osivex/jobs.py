"""Job finder (Stage 7): relevant jobs and subcontract leads into the tracker's Jobs tab.

    sources (osivex/job_sources.py)     USAJOBS API, public Greenhouse / Ashby boards
    relevance + age                     config/profile.toml; older than
                                        OSIVEX_JOBS_MAX_AGE_DAYS (14) skipped
    dedup                               against every Jobs row: by URL and by company+title
    score (osivex/job_fit.py)           rules; min_score from the profile
    cap                                 OSIVEX_JOBS_DAILY (15) new rows, best first
    reason (osivex/job_reason.py)       cheap model for the top OSIVEX_JOBS_REASON_MAX (5)
    Jobs tab                            append-only, status New; Art owns status and notes
    Hire-1099 leads                     a `subcontractor = true` company with a matching
                                        non-W2 job -> Organizations row, track Hire-1099,
                                        To research (unless the company is already there)

Art applies by hand. Nothing here writes an email: a Hire-1099 lead goes through the
usual contact finder, Writer and Gmail draft rules; Hire-W2 never gets a draft.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable, Iterable

from osivex.job_fit import Fit, Profile, relevant, score
from osivex.job_sources import FetchResult, Job, Sources, fetch_all, norm_url
from osivex.tracker import JOB_COLUMNS, TO_RESEARCH

DAILY_ENV, AGE_ENV = "OSIVEX_JOBS_DAILY", "OSIVEX_JOBS_MAX_AGE_DAYS"
LEAD_TRACK, LEAD_SEGMENT = "Hire-1099", "508 contractor"
LEAD_TYPES = {"1099", "contract", "C2C", ""}  # not W2; "" = the posting does not say
JOBS_CSV = "jobs.csv"


@dataclass
class JobsConfig:
    daily: int = 15
    max_age_days: int = 14

    @classmethod
    def from_env(cls, env: dict | None = None, log: Callable[[str], None] = print):
        env = os.environ if env is None else env
        c = cls()
        for name, attr, low in ((DAILY_ENV, "daily", 0), (AGE_ENV, "max_age_days", 1)):
            raw = (env.get(name) or "").strip()
            if not raw:
                continue
            if raw.isdigit() and int(raw) >= low:
                setattr(c, attr, int(raw))
            else:
                log(f"WARNING: {name}={raw!r} is not a whole number >= {low}; "
                    f"using {getattr(c, attr)}")
        return c


# ---- dedup --------------------------------------------------------------------------------

def title_key(company: str | None, title: str | None) -> str:
    """'Acme Digital' + 'Accessibility Tester (Remote)' -> 'acmedigital|accessibilitytesterremote'."""
    norm = lambda s: re.sub(r"[^a-z0-9]+", "", (s or "").lower())  # noqa: E731
    return f"{norm(company)}|{norm(title)}"


@dataclass
class Seen:
    urls: set[str] = field(default_factory=set)
    titles: set[str] = field(default_factory=set)

    @classmethod
    def from_rows(cls, rows: Iterable[dict]) -> "Seen":
        s = cls()
        for r in rows:
            s.add(r.get("url"), r.get("company"), r.get("title"))
        return s

    def add(self, url, company, title) -> None:
        if (url or "").strip():
            self.urls.add(norm_url(url))
        if (company or "").strip() and (title or "").strip():
            self.titles.add(title_key(company, title))

    def why(self, job: Job) -> str:
        if norm_url(job.url) in self.urls:
            return "url"
        if title_key(job.company, job.title) in self.titles:
            return "company+title"
        return ""


# ---- selection ----------------------------------------------------------------------------

@dataclass
class Picked:
    job: Job
    fit: Fit
    reason: str = ""  # the fit_reason written to the sheet

    def row(self, found_at: str) -> dict:
        j, f = self.job, self.fit
        src = "USAJOBS" if j.source == "usajobs" else \
            f"{j.source.split(':', 1)[0].capitalize()} ({j.source.split(':', 1)[-1]})"
        return {"found_at": found_at, "source": src, "company": j.company, "title": j.title,
                "location": j.location, "remote": {True: "yes", False: "no"}.get(f.remote, ""),
                "type": f.type, "clearance": f.clearance, "url": j.url, "posted": j.posted,
                "fit_score": str(f.score), "fit_reason": self.reason or f.reason,
                "status": "New", "notes": ""}


@dataclass
class Selection:
    picked: list[Picked] = field(default_factory=list)
    leads: list[Picked] = field(default_factory=list)   # candidates for Hire-1099 rows
    read: int = 0
    irrelevant: int = 0
    old: int = 0
    known: int = 0
    low: int = 0
    over_cap: int = 0


def too_old(job: Job, today: date, max_age_days: int) -> bool:
    if not job.posted:
        return False  # unknown date: kept, the row shows an empty `posted`
    try:
        return date.fromisoformat(job.posted) < today - timedelta(days=max_age_days)
    except ValueError:
        return False


def select(jobs: Iterable[Job], rows: list[dict], prof: Profile, cfg: JobsConfig,
           today: date) -> Selection:
    """Pure: which jobs become new rows today, best first, and which are lead candidates."""
    sel = Selection()
    seen = Seen.from_rows(rows)
    fresh: list[Picked] = []
    for job in jobs:
        sel.read += 1
        if not relevant(job, prof):
            sel.irrelevant += 1
            continue
        if too_old(job, today, cfg.max_age_days):
            sel.old += 1
            continue
        fit = score(job, prof)
        if fit.score < int(prof.scoring["min_score"]):
            sel.low += 1
            continue
        p = Picked(job, fit)
        if job.board.get("subcontractor") and fit.type in LEAD_TYPES:
            sel.leads.append(p)
        if seen.why(job):
            sel.known += 1
            continue
        seen.add(job.url, job.company, job.title)  # the same job from two queries
        fresh.append(p)
    fresh.sort(key=lambda p: (-p.fit.score, _neg_day(p.job.posted), p.job.title.lower()))
    sel.picked = fresh[:cfg.daily]
    sel.over_cap = max(0, len(fresh) - cfg.daily)
    return sel


def _neg_day(posted: str) -> int:
    """Newest first: an ISO date as a negative number ('' sorts last)."""
    return -int(posted.replace("-", "")) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", posted) else 0


# ---- Hire-1099 leads ------------------------------------------------------------------------

def lead_rows(sel: Selection, org_rows: list[dict], timestamp: str) -> list[tuple[dict, dict]]:
    """(Organizations row, event) for each subcontractor not yet in the tracker.

    Dedup is the org finder's (name or domain against every row, whatever its status:
    Closed and Do not contact rows are never added again)."""
    from osivex.org_finder import Known
    known = Known.from_rows(org_rows)
    out = []
    for p in sel.leads:
        b = p.job.board
        if known.why(_Cand(b["company"], b["website"])):
            continue
        known.add(b["company"], b["website"])
        note = (f"Hire-1099 lead from job posting: {p.job.title} "
                f"({p.fit.type or 'type not stated'}) {p.job.url}")
        row = {"org": b["company"], "url": b["website"], "track": LEAD_TRACK,
               "segment": LEAD_SEGMENT, "status": TO_RESEARCH,
               "source": f"Jobs: {p.job.url}", "_new_row_notes": note}
        event = {"timestamp": timestamp, "org": b["company"], "url": b["website"],
                 "event": "org_added", "details": note[:500]}
        out.append((row, event))
    return out


@dataclass
class _Cand:
    """The shape osivex/org_finder.Known.why reads (org + source URLs)."""
    org: str
    website: str

    @property
    def urls(self):
        return [(self.website, "jobs")]


# ---- the step -------------------------------------------------------------------------------

class JobStep:
    """One job finder run, for `run.py --find-jobs` and the `--daily` step.

    run(org_rows) reads the sources, picks today's jobs, appends them to the Jobs tab
    (not in a dry run), queues the Hire-1099 lead rows (flushed by the caller), writes
    out/jobs.csv and returns the lead rows as the sheet will hold them, so `--daily`
    researches them in the same run."""

    def __init__(self, tracker, cfg: JobsConfig | None = None, *, dry_run: bool = False,
                 sources: Sources | None = None, profile: Profile | None = None,
                 get_json: Callable | None = None, reasoner=None, env: dict | None = None,
                 today: date | None = None, now: Callable[[], str] | None = None,
                 log: Callable[[str], None] = print):
        from osivex.tracker import now_iso
        self.tracker = tracker
        self.cfg = cfg or JobsConfig.from_env(env, log=log)
        self.dry_run = dry_run
        self._sources, self._profile = sources, profile
        self.get_json = get_json
        self.reasoner = reasoner
        self.env = env
        self.today = today
        self.now = now or now_iso
        self.log = log
        self.fetched: FetchResult | None = None
        self.sel: Selection | None = None
        self.rows: list[dict] = []
        self.leads: list[tuple[dict, dict]] = []
        self.errors: list[str] = []
        self.off = ""

    def run(self, org_rows: list[dict]) -> list[dict]:
        from osivex import output
        from osivex.tracker import merge_org
        if self.cfg.daily <= 0:
            self.off = f"{DAILY_ENV}=0"
            return []
        today = self.today or date.fromisoformat(self.now()[:10])
        sources = self._sources or Sources.load()
        prof = self._profile or Profile.load()
        existing = self.tracker.read_jobs()  # raises: no dedup, no write
        kw = {"get_json": self.get_json} if self.get_json is not None else {}
        self.fetched = fetch_all(sources, self.cfg.max_age_days, env=self.env, log=self.log,
                                 **kw)
        self.errors += self.fetched.fatal
        self.sel = select(self.fetched.jobs, existing, prof, self.cfg, today)
        if self.reasoner is None:
            from osivex.job_reason import Reasoner
            self.reasoner = Reasoner(prof, env=self.env, log=self.log)
        for p in self.sel.picked:
            p.reason = self.reasoner.reason(p.job, p.fit) or ""
        found_at = self.now()
        self.rows = [p.row(found_at) for p in self.sel.picked]
        self.leads = lead_rows(self.sel, org_rows, found_at)
        for r in self.rows:
            self.log(f"  {r['fit_score']:>3}  {r['company'][:24]:<24} {r['title'][:50]:<50} "
                     f"{r['type'] or '-':<8} {r['url']}")
        for row, _ in self.leads:
            self.log(f"  Hire-1099 lead: {row['org']} ({row['url']})"
                     + (" [dry run: not added]" if self.dry_run else ""))
        output.OUT.mkdir(parents=True, exist_ok=True)
        from osivex.org_sources import write_csv
        safe = lambda v: re.sub(r"[\r\n]+", " ", str(v or ""))  # noqa: E731
        write_csv(output.OUT / JOBS_CSV, JOB_COLUMNS,
                  [{c: safe(r.get(c)) for c in JOB_COLUMNS} for r in self.rows])
        if self.dry_run:
            return []
        self.tracker.append_jobs(self.rows)
        for row, event in self.leads:
            self.tracker.record(row, event)
        return [merge_org(None, row, found_at) for row, _ in self.leads]

    def manual_line(self, sources: Sources | None = None) -> str:
        """Companies without a public feed, for Art to look at by hand (Mondays)."""
        s = sources or self._sources or Sources.load()
        if not s.manual:
            return ""
        return "Jobs to check by hand (no public feed): " + "; ".join(
            f"{m['company']} {m['url']}" for m in s.manual)

    def describe(self) -> str:
        if self.off:
            return f"Job finder: off ({self.off})"
        if self.sel is None or self.fetched is None:
            return "Job finder: not run"
        f, s = self.fetched, self.sel
        bits = [f"{len(self.rows)} new job(s)" + (" (dry run, nothing written)"
                                                   if self.dry_run else " in Jobs"),
                f"{len(self.leads)} Hire-1099 lead(s)",
                f"{s.read} read", f"{s.known} already in Jobs", f"{s.old} older than "
                f"{self.cfg.max_age_days} days", f"{s.irrelevant} not relevant",
                f"{s.low} below min score"]
        if s.over_cap:
            bits.append(f"{s.over_cap} over {DAILY_ENV}={self.cfg.daily}")
        if self.reasoner is not None and hasattr(self.reasoner, "describe"):
            bits.append(self.reasoner.describe())
        line = "Job finder: " + ", ".join(bits)
        if f.skipped:
            line += "; skipped: " + "; ".join(f"{k} ({v})" for k, v in f.skipped.items())
        if f.failed:
            line += "; failed: " + "; ".join(f"{k} ({v[:100]})" for k, v in f.failed.items())
        return line
