"""Job finder sources (Stage 7): official APIs and public job-board feeds only.

    USAJOBS Search API    https://data.usajobs.gov/api/Search (key: USAJOBS_API_KEY,
                          USAJOBS_EMAIL as the User-Agent, as OPM asks)
    Greenhouse Job Board  https://boards-api.greenhouse.io/v1/boards/<token>/jobs?content=true
    Ashby Posting API     https://api.ashbyhq.com/posting-api/job-board/<token>

No LinkedIn, Indeed, Glassdoor or page scraping: a company without a public feed is a
`[[manual]]` link in config/job_sources.toml that Art checks by hand.

The parsers are pure (JSON in, `Job` out) and tested on saved fixtures. `fetch_all`
does the HTTP, one source at a time: a source that fails is reported and the others
still run.
"""
from __future__ import annotations

import html
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parent.parent
SOURCES_FILE = ROOT / "config" / "job_sources.toml"
USAJOBS_URL = "https://data.usajobs.gov/api/Search"
GREENHOUSE_URL = "https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"
ASHBY_URL = "https://api.ashbyhq.com/posting-api/job-board/{token}"
KEY_ENV, EMAIL_ENV = "USAJOBS_API_KEY", "USAJOBS_EMAIL"
ATS = ("greenhouse", "ashby")
# Generic, no personal details (USAJOBS gets the email it asks for, nothing else does).
USER_AGENT = "osivex-agent job finder (read-only, a few requests a day)"
TIMEOUT = 30


@dataclass
class Job:
    """One posting, as the sources give it. Scoring lives in osivex/job_fit.py."""
    source: str                    # usajobs | greenhouse:<token> | ashby:<token>
    company: str
    title: str
    url: str
    location: str = ""
    remote: bool | None = None     # None = the source does not say
    posted: str = ""               # YYYY-MM-DD, "" when unknown
    employment: str = ""           # what the source says (FullTime, Contract, ...)
    clearance: str = ""            # what the source says (USAJOBS field), "" otherwise
    federal: bool = False          # a federal (USAJOBS) position: a W2 employee
    description: str = ""          # plain text
    board: dict = field(default_factory=dict)  # the [[boards]] entry, {} for USAJOBS


# ---- config ------------------------------------------------------------------------------

@dataclass
class Sources:
    usajobs: dict = field(default_factory=dict)
    boards: list[dict] = field(default_factory=list)
    manual: list[dict] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path | None = None) -> "Sources":
        data = tomllib.loads((path or SOURCES_FILE).read_text(encoding="utf-8"))
        return cls.from_dict(data)

    @classmethod
    def from_dict(cls, data: dict) -> "Sources":
        boards = []
        for b in data.get("boards", []):
            missing = [k for k in ("company", "ats", "token", "website") if not b.get(k)]
            if missing:
                raise ValueError(f"config/job_sources.toml: board {b} misses {missing}")
            if b["ats"] not in ATS:
                raise ValueError(f"config/job_sources.toml: unknown ats {b['ats']!r} "
                                 f"(known: {', '.join(ATS)})")
            boards.append({**b, "subcontractor": bool(b.get("subcontractor"))})
        return cls(usajobs=data.get("usajobs") or {}, boards=boards,
                   manual=list(data.get("manual") or []))


# ---- text helpers ------------------------------------------------------------------------

_TAG = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"\s+")


def plain(text: str | None) -> str:
    """HTML (Greenhouse sends it escaped once more) -> one line of plain text."""
    t = html.unescape(html.unescape(text or ""))
    t = _TAG.sub(" ", t)
    return _SPACE.sub(" ", t.replace("\xa0", " ")).strip()


def day(value: str | None) -> str:
    """'2026-11-20T12:41:03-05:00' -> '2026-11-20'; '' when it is not a date."""
    m = re.match(r"(\d{4}-\d{2}-\d{2})", (value or "").strip())
    return m.group(1) if m else ""


def norm_url(url: str | None) -> str:
    """The dedup form of a posting URL: lowercase scheme and host, no default port, no
    fragment, no utm_ parameters, no trailing slash. Other query parameters stay
    (`?gh_jid=123` is the job itself on some boards)."""
    p = urlsplit((url or "").strip())
    if not p.scheme or not p.netloc:
        return (url or "").strip().lower()
    host = (p.hostname or "").lower()
    if p.port and not ((p.scheme == "https" and p.port == 443) or
                       (p.scheme == "http" and p.port == 80)):
        host = f"{host}:{p.port}"
    query = urlencode([(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith("utm_")])
    return urlunsplit((p.scheme.lower(), host, p.path.rstrip("/"), query, ""))


# ---- parsers (pure) ----------------------------------------------------------------------

def parse_usajobs(data: dict) -> list[Job]:
    items = ((data or {}).get("SearchResult") or {}).get("SearchResultItems") or []
    jobs = []
    for it in items:
        d = it.get("MatchedObjectDescriptor") or {}
        details = (d.get("UserArea") or {}).get("Details") or {}
        url = d.get("PositionURI") or ""
        title = (d.get("PositionTitle") or "").strip()
        if not url or not title:
            continue
        where = d.get("PositionLocationDisplay") or "; ".join(
            loc.get("LocationName", "") for loc in d.get("PositionLocation") or [])
        remote = details.get("RemoteIndicator")
        if remote is None:
            remote = "remote" in where.lower() or None
        duties = details.get("MajorDuties") or []
        desc = " ".join([details.get("JobSummary") or "",
                         " ".join(duties) if isinstance(duties, list) else str(duties),
                         d.get("QualificationSummary") or ""])
        sched = ", ".join(s.get("Name", "") for s in d.get("PositionSchedule") or [])
        offer = ", ".join(s.get("Name", "") for s in d.get("PositionOfferingType") or [])
        agency = d.get("OrganizationName") or d.get("DepartmentName") or "USAJOBS"
        jobs.append(Job(source="usajobs", company=agency.strip(), title=title, url=url,
                        location=where.strip(), remote=bool(remote) if remote is not None
                        else None, posted=day(d.get("PublicationStartDate")),
                        employment=", ".join(x for x in (sched, offer) if x),
                        clearance=str(details.get("SecurityClearance") or "").strip(),
                        federal=True, description=plain(desc)))
    return jobs


def parse_greenhouse(data: dict, board: dict) -> list[Job]:
    jobs = []
    for j in (data or {}).get("jobs") or []:
        url, title = j.get("absolute_url") or "", (j.get("title") or "").strip()
        if not url or not title:
            continue
        loc = ((j.get("location") or {}).get("name") or "").strip()
        meta = " ".join(str(m.get("value") or "") for m in j.get("metadata") or []
                        if isinstance(m, dict))
        jobs.append(Job(source=f"greenhouse:{board['token']}", company=board["company"],
                        title=title, url=url, location=loc,
                        remote=True if "remote" in loc.lower() else None,
                        posted=day(j.get("first_published") or j.get("updated_at")),
                        employment=meta.strip(), description=plain(j.get("content")),
                        board=board))
    return jobs


def parse_ashby(data: dict, board: dict) -> list[Job]:
    jobs = []
    for j in (data or {}).get("jobs") or []:
        if j.get("isListed") is False:  # "should only be available via direct link"
            continue
        url, title = j.get("jobUrl") or "", (j.get("title") or "").strip()
        if not url or not title:
            continue
        locs = [j.get("location") or ""] + [
            (s.get("location") if isinstance(s, dict) else str(s)) or ""
            for s in j.get("secondaryLocations") or []]
        remote = j.get("isRemote")
        if remote is None and j.get("workplaceType"):
            remote = str(j["workplaceType"]).lower() == "remote"
        jobs.append(Job(source=f"ashby:{board['token']}", company=board["company"],
                        title=title, url=url, location="; ".join(x for x in locs if x),
                        remote=remote, posted=day(j.get("publishedAt")),
                        employment=str(j.get("employmentType") or ""),
                        description=plain(j.get("descriptionPlain") or j.get("descriptionHtml")),
                        board=board))
    return jobs


# ---- HTTP --------------------------------------------------------------------------------

class SourceError(RuntimeError):
    """One source could not be read. `fatal` = our side is wrong (bad key): Art must act."""

    def __init__(self, message: str, fatal: bool = False):
        self.fatal = fatal
        super().__init__(message)


def http_json(url: str, headers: dict | None = None, params: dict | None = None,
              sleep: Callable[[float], None] | None = None,
              log: Callable[[str], None] = print) -> dict:
    """GET JSON with the shared retry policy (429 / 5xx / timeouts retried)."""
    import requests

    from osivex.retry import FatalAPIError, RetriesExhausted, call_with_retry

    def get():
        r = requests.get(url, headers={"User-Agent": USER_AGENT, **(headers or {})},
                         params=params, timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()

    kw = {"policy": JOBS_HTTP, "log": log}
    if sleep is not None:
        kw["sleep"] = sleep
    try:
        return call_with_retry(get, **kw)
    except FatalAPIError as e:
        raise SourceError(str(e), fatal=e.status in (401, 403)) from None
    except (RetriesExhausted, ValueError) as e:
        raise SourceError(str(e)) from None


def _http_status(e: BaseException) -> int | None:
    resp = getattr(e, "response", None)
    return getattr(resp, "status_code", None)


def _http_retryable(e: BaseException) -> bool:
    import requests
    if isinstance(e, (requests.ConnectionError, requests.Timeout)):
        return True
    s = _http_status(e)
    return s is not None and (s == 429 or s >= 500)


def _policy():
    import requests

    from osivex.retry import RetryPolicy
    return RetryPolicy("Job source", (requests.HTTPError, requests.ConnectionError,
                                      requests.Timeout), _http_status, _http_retryable,
                       {401: "the API key was refused (check USAJOBS_API_KEY and "
                             "USAJOBS_EMAIL)",
                        403: "access refused (check USAJOBS_API_KEY and USAJOBS_EMAIL)",
                        404: "not found (the board token may have changed)"})


JOBS_HTTP = _policy()


@dataclass
class FetchResult:
    jobs: list[Job] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)   # source -> jobs read
    failed: dict[str, str] = field(default_factory=dict)   # source -> why
    fatal: list[str] = field(default_factory=list)         # failures Art must fix
    skipped: dict[str, str] = field(default_factory=dict)  # source -> why not asked


def usajobs_params(query: dict, max_age_days: int, per_page: int) -> dict:
    return {**{k: str(v) for k, v in query.items()}, "DatePosted": str(min(max_age_days, 60)),
            "ResultsPerPage": str(per_page), "WhoMayApply": "Public"}


def fetch_all(sources: Sources, max_age_days: int, env: dict | None = None,
              get_json: Callable = http_json, log: Callable[[str], None] = print) -> FetchResult:
    """Read every source. `get_json(url, headers=, params=, log=)` is swapped in tests."""
    env = os.environ if env is None else env
    res = FetchResult()
    u = sources.usajobs
    if u.get("enabled", True) and u.get("queries"):
        key, email = (env.get(KEY_ENV) or "").strip(), (env.get(EMAIL_ENV) or "").strip()
        if not key or not email:
            res.skipped["usajobs"] = f"{KEY_ENV} / {EMAIL_ENV} not set"
            log(f"  WARNING: USAJOBS skipped: {KEY_ENV} / {EMAIL_ENV} not set")
        else:
            headers = {"Host": "data.usajobs.gov", "User-Agent": email, "Authorization-Key": key}
            n = 0
            for q in u["queries"]:
                try:
                    data = get_json(USAJOBS_URL, headers=headers, log=log,
                                    params=usajobs_params(q, max_age_days,
                                                          int(u.get("results_per_page", 100))))
                except SourceError as e:
                    res.failed["usajobs"] = str(e)[:200]
                    if e.fatal:
                        res.fatal.append(f"USAJOBS: {str(e)[:200]}")
                    log(f"  USAJOBS query {q}: {e}")
                    break
                got = parse_usajobs(data)
                n += len(got)
                res.jobs += got
            res.counts["usajobs"] = n
    for b in sources.boards:
        name = f"{b['ats']}:{b['token']}"
        url = (GREENHOUSE_URL if b["ats"] == "greenhouse" else ASHBY_URL).format(token=b["token"])
        try:
            data = get_json(url, log=log)
        except SourceError as e:
            res.failed[name] = str(e)[:200]
            log(f"  {b['company']} ({name}): {e}")
            continue
        got = parse_greenhouse(data, b) if b["ats"] == "greenhouse" else parse_ashby(data, b)
        res.counts[name] = len(got)
        res.jobs += got
    return res
