"""Outreach tracker: one row per organization plus an append-only event log.

The pipeline talks to a TrackerStore, never to Google Sheets directly, so the
backend can change later (SQLite, Postgres) without touching the pipeline.

    SheetsStore  osivex/sheets.py — the real Google Sheet (two tabs)
    MemoryStore  in-memory, for tests
    NullStore    tracker not configured: does nothing, says so once

Writes are buffered: `upsert_org` and `add_event` only queue; `flush` re-reads the
current rows, merges, and writes everything at once. Re-reading right before the
write means edits Art made in the sheet during the run are respected.

Who owns what (merge_org):
- `notes` belongs to Art: never written by the agent on an existing row. The one
  exception is a row the org finder creates (Stage 6): `_new_row_notes` seeds the
  cell of a brand-new row (e.g. "check mega-menu keyboard" for CivicPlus sites).
- `cms`, `overlay`, `source`, `verified` (Stage 6, org finder): filled only when empty.
- `org`, `url` form the key; never changed after the row exists.
- `track`, `segment`, `population`, `employees`, `contact`, `contact_role`, `email`,
  `email_source`: filled only when empty (Art's hand-made rows get completed, his
  edits are kept). `email` is only ever an address the organization published,
  `email_source` the page it came from (rule 5); the contact finder (Stage 4) fills
  them only from a page it fetched (osivex/contact_step.py).
- `status`: the agent only moves its own statuses forward (AGENT_ORDER). Any other
  value (Ready to send, Sent, Replied, Follow-up, Closed, or anything Art typed) is
  human-owned and never touched.
- `verdict`, `reason`, `pages_checked`, `blocked_pages`, `draft_path`,
  `gmail_draft_id`, `gmail_draft_link`, `gmail_thread_id`, `gmail_message_id`,
  `subject`: written with the status. When a later run is worse (or the row is
  human-owned), only `last_checked` changes; the outcome is still logged in Events.
- `video`: Art's link to the screen reader clip; filled only when empty.
- Follow-ups (Stage 5, osivex/followups.py) are the one exception to "human statuses
  are never touched": `sent_at`, `follow_up_count`, `last_follow_up_at`,
  `follow_up_draft_id`, `follow_up_sent_at`, `reason` and the moves
  Sent -> Follow-up -> Closed are written only through `_expect_status`
  (compare-and-set): at flush time the cell must still hold the status the agent
  saw, otherwise nothing is written. `sent_at` is written once and never replaced.
  Replied, Closed and Do not contact are never changed.
- `Test` (Art's mark for a test / demo row) is human-owned like the others, and
  `off_limits` also treats the W3C BAD demo URL as one: the scheduled run,
  follow-ups and the Gmail step never touch such a row; a run by hand still works.
- `updated_at`: set whenever the agent changes a cell.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Iterable, Protocol

from osivex.runlog import target_key

ORGS_TAB = "Organizations"
EVENTS_TAB = "Events"
ORG_COLUMNS = ["org", "url", "track", "segment", "population", "employees", "contact",
               "contact_role", "email", "email_source",
               "status", "verdict", "reason", "pages_checked", "blocked_pages",
               "draft_path", "gmail_draft_id", "gmail_draft_link", "gmail_thread_id",
               "gmail_message_id", "subject", "video", "sent_at", "follow_up_count",
               "last_follow_up_at", "follow_up_draft_id", "follow_up_sent_at",
               "last_checked", "updated_at", "notes",
               # Stage 6 (org finder): added at the end so existing sheets keep their layout.
               "cms", "overlay", "source", "verified"]
EVENT_COLUMNS = ["timestamp", "org", "url", "event", "details"]
# Stage 7 (job finder, osivex/jobs.py): one row per job posting, append-only. The agent
# never changes a row once it is written: `status` and `notes` are Art's.
JOBS_TAB = "Jobs"
JOB_COLUMNS = ["found_at", "source", "company", "title", "location", "remote", "type",
               "clearance", "url", "posted", "fit_score", "fit_reason", "status", "notes"]
JOB_STATUSES = ["New", "Applied", "Skipped", "Interview", "Rejected", "Offer"]

TO_RESEARCH = "To research"
NEEDS_VIDEO = "Needs video"
DRAFTED = "Drafted"
SENT = "Sent"
FOLLOW_UP = "Follow-up"
CLOSED = "Closed"
REPLIED = "Replied"
DO_NOT_CONTACT = "Do not contact"  # rule 6: never draft to this address again
TEST = "Test"  # Art's mark for a test / demo row: --daily, follow-ups and Gmail skip it
# Agent statuses, lowest first. The agent never moves a row backwards in this list.
AGENT_ORDER = [TO_RESEARCH, "failed", "needs_manual", "needs_draft", "skipped",
               "needs_human", NEEDS_VIDEO, DRAFTED]
RANK = {s: i for i, s in enumerate(AGENT_ORDER)}
HUMAN_STATUSES = ["To research", "Needs video", "Ready to send", SENT, REPLIED,
                  FOLLOW_UP, CLOSED, DO_NOT_CONTACT, TEST]
# Every value of the status dropdown in the sheet, in the order Art reads them.
ALL_STATUSES = [TO_RESEARCH, NEEDS_VIDEO, DRAFTED, "Ready to send", SENT, REPLIED,
                FOLLOW_UP, CLOSED, DO_NOT_CONTACT, TEST, "needs_human", "needs_draft", "needs_manual",
                "skipped", "failed"]


def status_rank(status: str | None) -> int | None:
    """Rank of an agent status, case-insensitive ("drafted" == "Drafted").
    None for an empty value; -1 for a human status or anything typed by hand."""
    s = (status or "").strip().lower()
    if not s:
        return None
    return next((i for i, a in enumerate(AGENT_ORDER) if a.lower() == s), -1)

EVENTS = ("checked", "needs_manual", "skipped", "drafted", "drafted_gmail", "needs_human",
          "failed", "sent", "replied", "follow_up", "closed", "contact_found",
          "contact_not_found", "contact_candidate", "org_added", "org_needs_manual")
FILL_IF_EMPTY = ("track", "segment", "population", "employees", "contact", "contact_role",
                 "email", "email_source", "video", "cms", "overlay", "source", "verified")
OUTCOME_COLUMNS = ("verdict", "reason", "pages_checked", "blocked_pages", "draft_path",
                   "gmail_draft_id", "gmail_draft_link", "gmail_thread_id",
                   "gmail_message_id", "subject")
# Written only with `_expect_status` (follow-ups): see the module docstring.
FOLLOW_UP_COLUMNS = ("status", "reason", "sent_at", "follow_up_count", "last_follow_up_at",
                     "follow_up_draft_id", "follow_up_sent_at")
VIDEO_TRACKS = {"Direct", "Partner"}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def row_key(row: dict) -> str:
    return target_key((row.get("org") or "").strip(), row.get("url"))


def _blank(v) -> bool:
    return v is None or str(v).strip() == ""


def merge_org(existing: dict | None, incoming: dict, now: str | None = None) -> dict:
    """The cells to write for one organization: {column: value}. Empty dict = no change.

    `existing` is the row as it is in the store (None for a new row). `incoming` is
    what the agent knows; missing / None keys mean "nothing to say".
    """
    now = now or now_iso()
    inc = {k: v for k, v in incoming.items() if k in ORG_COLUMNS and k != "notes"
           and v is not None}
    if existing is None:
        row = {c: "" for c in ORG_COLUMNS}
        row.update({k: str(v) for k, v in inc.items()})
        if not _blank(incoming.get("_new_row_notes")):
            row["notes"] = str(incoming["_new_row_notes"])
        if _blank(row["status"]):
            row["status"] = TO_RESEARCH
        row["updated_at"] = now
        return row

    changes: dict[str, str] = {}

    def put(col: str, value) -> None:
        if str(value) != str(existing.get(col) or ""):
            changes[col] = str(value)

    expect = incoming.get("_expect_status")
    if expect is not None:
        # Follow-ups: compare-and-set on a status Art owns. If Art changed the status
        # since the agent read it (Replied, Closed...), nothing is written.
        cur = (existing.get("status") or "").strip().lower()
        if cur != str(expect).strip().lower():
            return {}
        for col in FOLLOW_UP_COLUMNS:
            if col not in inc:
                continue
            if col == "sent_at" and not _blank(existing.get("sent_at")):
                continue  # stamped once, never replaced
            put(col, inc[col])
        if changes:
            changes["updated_at"] = now
        return changes

    for col in FILL_IF_EMPTY:
        if not _blank(inc.get(col)) and _blank(existing.get(col)):
            put(col, inc[col])
    # A value the agent itself wrote earlier may be replaced by a newer agent result
    # (`--find-contacts --refind`), but only while the cell still holds exactly that
    # old value: anything Art changed by hand stays.
    for col, old in (incoming.get("_agent_old") or {}).items():
        if col in FILL_IF_EMPTY and not _blank(inc.get(col)) and not _blank(old) and \
                str(existing.get(col) or "").strip().lower() == str(old).strip().lower():
            put(col, inc[col])

    new_status = inc.get("status")
    if not _blank(new_status):
        cur = (existing.get("status") or "").strip()
        cur_rank = status_rank(cur)
        human_owned = cur_rank == -1  # Ready to send, Sent, ... or a value typed by hand
        if not human_owned and status_rank(new_status) >= (cur_rank if cur_rank is not None
                                                            else -1):
            if cur.lower() != new_status.lower():  # same status in other case: leave it
                put("status", new_status)
            for col in OUTCOME_COLUMNS:
                if col in inc:
                    put(col, inc[col])
    if not _blank(inc.get("last_checked")):
        put("last_checked", inc["last_checked"])
    if changes:
        changes["updated_at"] = now
    return changes


def emails_in(cell: str | None) -> set[str]:
    """Addresses in one email cell, lowercased ("a@x.gov; b@x.gov" -> both)."""
    import re
    return {e.lower() for e in re.findall(r"[^\s,;<>]+@[^\s,;<>]+", cell or "")}


def do_not_contact(rows: Iterable[dict]) -> set[str]:
    """Every address on a row with status Do not contact (rule 6). Checked by address
    across all rows: the same address is never drafted again, for any organization."""
    out: set[str] = set()
    for r in rows:
        if (r.get("status") or "").strip().lower() == DO_NOT_CONTACT.lower():
            out |= emails_in(r.get("email"))
    return out


# Demo sites that are never a real recipient, whatever the row says (rule 8: demos
# use only W3C BAD or synthetic pages). (host, path prefix), lowercase.
DEMO_SITES = (("w3.org", "/wai/demos/"),)


def is_demo_url(url: str | None) -> bool:
    from urllib.parse import urlparse
    p = urlparse((url or "").strip())
    h = (p.hostname or "").lower()
    path = (p.path or "/").lower()
    return any((h == host or h.endswith("." + host)) and path.startswith(prefix)
               for host, prefix in DEMO_SITES)


def off_limits(row: dict | None, url: str | None = None) -> str | None:
    """Why a row is a test / demo row that the scheduled run, follow-ups and Gmail must
    not touch; None for a real row. A run by hand still checks and writes files."""
    row = row or {}
    if (row.get("status") or "").strip().lower() == TEST.lower():
        return f"status {TEST}"
    if is_demo_url(url or row.get("url")):
        return "demo site (w3.org/WAI/demos)"
    return None



# ---- from pipeline results to tracker rows -------------------------------------

def target_row(t) -> dict:
    """A row for a target from targets.csv before it is processed (status To research)."""
    return {"org": t.org or t.name, "url": t.url or "", "track": t.track,
            "segment": t.segment, "population": t.population, "employees": t.employees,
            "contact": t.contact, "email": t.recipient,
            "email_source": t.email_source if t.recipient else None,
            "video": t.video, "status": TO_RESEARCH}


def sheet_status(pipeline_status: str, *, mode: str = "full", track: str = "",
                 has_video: bool = False) -> str:
    """Pipeline status (osivex/runlog.py) -> the status shown in the tracker."""
    if pipeline_status == "ok":
        if mode == "check-only":
            return "needs_draft"  # worth contacting, the draft is still owed
        return NEEDS_VIDEO if track in VIDEO_TRACKS and not has_video else DRAFTED
    return pipeline_status if pipeline_status in RANK else "failed"


def event_name(pipeline_status: str, mode: str = "full") -> str:
    return {"ok": "checked" if mode == "check-only" else "drafted",
            "skipped": "skipped", "needs_manual": "needs_manual",
            "needs_human": "needs_human"}.get(pipeline_status, "failed")


def outcome(org: str, url: str, summary: dict, *, mode: str = "full", track: str = "",
            has_video: bool = False, timestamp: str | None = None) -> tuple[dict, dict]:
    """(row update, event) for one processed target."""
    ts = timestamp or summary.get("timestamp") or now_iso()
    pst = summary.get("status", "failed")
    row = {"org": org, "url": url or "",
           "status": sheet_status(pst, mode=mode, track=track, has_video=has_video),
           "verdict": summary.get("verdict") or "", "reason": summary.get("reason", ""),
           "pages_checked": summary.get("pages_checked", ""),
           "blocked_pages": summary.get("blocked_pages", ""),
           "draft_path": summary.get("draft_path") or "",
           "last_checked": ts}
    details = pst if pst != "needs_draft" else "needs_draft (draft still owed)"
    if summary.get("reason"):
        details += f": {summary['reason']}"
    event = {"timestamp": ts, "org": org, "url": url or "",
             "event": event_name(pst, mode), "details": details[:500]}
    return row, event


def event_key(e: dict) -> tuple:
    return (str(e.get("timestamp", "")), row_key(e), str(e.get("event", "")))


# ---- stores ---------------------------------------------------------------------

@dataclass
class FlushResult:
    created: int = 0
    updated: int = 0
    events: int = 0
    skipped: str = ""  # non-empty: nothing was written, and why

    def describe(self) -> str:
        if self.skipped:
            return f"Tracker skipped: {self.skipped}"
        return (f"Tracker updated: {self.created} new, {self.updated} changed, "
                f"{self.events} events")


class TrackerStore(Protocol):
    def load(self) -> None: ...
    def upsert_org(self, row: dict) -> None: ...
    def add_event(self, event: dict) -> None: ...
    def flush(self) -> FlushResult: ...
    def current(self, org: str, url: str | None) -> dict | None: ...


class NullStore:
    """Tracker not configured. Everything is a no-op."""

    def __init__(self, reason: str):
        self.reason = reason

    def load(self) -> None:
        pass

    def upsert_org(self, row: dict) -> None:
        pass

    def add_event(self, event: dict) -> None:
        pass

    def flush(self) -> FlushResult:
        return FlushResult(skipped=self.reason)

    def current(self, org: str, url: str | None) -> dict | None:
        return None


class BufferedStore:
    """Queues changes and writes them in one go. Subclasses implement the I/O:

    _read() -> (org rows in order, existing event keys)
    _write(updates: {row index: {col: value}}, new_rows: [dict], events: [dict])
    """

    def __init__(self, now: Callable[[], str] = now_iso):
        self.now = now
        self._orgs: list[dict] = []
        self._events: list[dict] = []
        self._snapshot: dict[str, dict] | None = None
        self._rows_snapshot: list[dict] = []
        self._events_snapshot: list[dict] = []
        self._last_event_rows: list[dict] = []  # set by _read: the Events tab as dicts

    def upsert_org(self, row: dict) -> None:
        self._orgs.append(dict(row))

    def add_event(self, event: dict) -> None:
        if event.get("event") not in EVENTS:
            raise ValueError(f"unknown event {event.get('event')!r}")
        self._events.append({c: str(event.get(c) or "") for c in EVENT_COLUMNS})

    def _ensure_snapshot(self) -> None:
        if self._snapshot is None:
            rows, _ = self._read()
            self._rows_snapshot = [dict(r) for r in rows if any(r.values())]
            self._snapshot = {row_key(r): r for r in self._rows_snapshot}
            self._events_snapshot = [dict(e) for e in self._last_event_rows if e]

    def current(self, org: str, url: str | None) -> dict | None:
        """The row as it is in the store at the first call of the run (read once and
        cached), or None. Queued, not yet flushed changes are not included."""
        self._ensure_snapshot()
        return self._snapshot.get(target_key((org or "").strip(), url))

    def all_rows(self) -> list[dict]:
        """Every organization row, as read at the first call of the run (cached)."""
        self._ensure_snapshot()
        return [dict(r) for r in self._rows_snapshot]

    def all_events(self) -> list[dict]:
        """Every event row, as read at the first call of the run (cached)."""
        self._ensure_snapshot()
        return [dict(e) for e in self._events_snapshot]

    def pending(self) -> int:
        return len(self._orgs) + len(self._events)

    def flush(self) -> FlushResult:
        if not self.pending():
            return FlushResult()
        rows, seen = self._read()
        index = {row_key(r): i for i, r in enumerate(rows) if any(r.values())}
        updates: dict[int, dict] = {}
        new_rows: list[dict] = []
        new_index: dict[str, int] = {}
        now = self.now()
        for inc in self._orgs:
            k = row_key(inc)
            if k in index:
                i = index[k]
                current = {**rows[i], **updates.get(i, {})}
                ch = merge_org(current, inc, now)
                if ch:
                    updates.setdefault(i, {}).update(ch)
            elif k in new_index:
                j = new_index[k]
                new_rows[j].update(merge_org(new_rows[j], inc, now))
            else:
                new_index[k] = len(new_rows)
                new_rows.append(merge_org(None, inc, now))
        # Several queued updates may cancel out (a replay): keep real changes only.
        net = {}
        for i, ch in updates.items():
            real = {c: v for c, v in ch.items()
                    if c != "updated_at" and v != str(rows[i].get(c) or "")}
            if real:
                net[i] = {**real, "updated_at": now}
        updates = net
        events = []
        for e in self._events:
            if event_key(e) not in seen:
                seen.add(event_key(e))
                events.append(e)
        self._write(updates, new_rows, events)
        self._orgs, self._events = [], []
        return FlushResult(created=len(new_rows), updated=len(updates), events=len(events))

    def _read(self) -> tuple[list[dict], set]:  # pragma: no cover - abstract
        raise NotImplementedError

    def _write(self, updates: dict[int, dict], new_rows: list[dict],
               events: list[dict]) -> None:  # pragma: no cover - abstract
        raise NotImplementedError


class MemoryStore(BufferedStore):
    """In-memory tracker for tests. `rows` and `events` can be edited directly to
    simulate Art changing the sheet between load and flush."""

    def __init__(self, rows: Iterable[dict] = (), events: Iterable[dict] = (),
                 jobs: Iterable[dict] = (), **kw):
        super().__init__(**kw)
        self.rows = [{c: str(r.get(c) or "") for c in ORG_COLUMNS} for r in rows]
        self.events = [dict(e) for e in events]
        self.jobs = [dict(j) for j in jobs]
        self.loaded = False
        self.writes = 0

    def load(self) -> None:
        self.loaded = True

    def _read(self):
        self._last_event_rows = [dict(e) for e in self.events]
        return [dict(r) for r in self.rows], {event_key(e) for e in self.events}

    def _write(self, updates, new_rows, events):
        self.writes += 1
        for i, ch in updates.items():
            self.rows[i].update(ch)
        self.rows += new_rows
        self.events += events

    # Jobs tab (Stage 7): read everything, append only.
    def read_jobs(self) -> list[dict]:
        return [dict(j) for j in self.jobs]

    def append_jobs(self, rows: list[dict]) -> None:
        self.jobs += [{c: str(r.get(c, "")) for c in JOB_COLUMNS} for r in rows]


@dataclass
class Tracker:
    """What the pipeline uses: a store plus safe, never-raising wrappers."""
    store: TrackerStore
    log: Callable[[str], None] = print
    failed: str = ""
    _warned: bool = field(default=False, repr=False)

    def record_target(self, t) -> None:
        self._safe(lambda: self.store.upsert_org(target_row(t)))

    def record_outcome(self, org: str, url: str, summary: dict, **kw) -> None:
        self.record(*outcome(org, url, summary, **kw))

    def update_row(self, row: dict) -> None:
        """Queue a row change with no event (same merge rules)."""
        self._safe(lambda: self.store.upsert_org(row))

    def record(self, row: dict, event: dict) -> None:
        self._safe(lambda: (self.store.upsert_org(row), self.store.add_event(event)))

    @property
    def available(self) -> bool:
        """False when the tracker is off or broken (rows cannot be read)."""
        return not isinstance(self.store, NullStore) and not self.failed

    def current(self, org: str, url: str | None) -> dict | None:
        """The row in the sheet, or None (no row, tracker off, or read failed: then
        `available` turns False so callers can be careful)."""
        try:
            return self.store.current(org, url)
        except Exception as e:  # noqa: BLE001 - the tracker must never break a run
            self.failed = str(e)[:300]
            self.log(f"  WARNING: tracker could not be read: {self.failed}")
            return None

    def all_rows(self) -> list[dict]:
        """Every row of the sheet ([] when the tracker is off or cannot be read)."""
        return self._read_all("all_rows")

    def all_events(self) -> list[dict]:
        """Every event of the sheet ([] when the tracker is off or cannot be read)."""
        return self._read_all("all_events")

    def _read_all(self, name: str) -> list[dict]:
        fn = getattr(self.store, name, None)
        if fn is None:
            return []
        try:
            return fn()
        except Exception as e:  # noqa: BLE001 - the tracker must never break a run
            self.failed = str(e)[:300]
            self.log(f"  WARNING: tracker could not be read: {self.failed}")
            return []

    def do_not_contact(self) -> set[str]:
        return do_not_contact(self.all_rows())

    # Jobs tab (Stage 7). Unlike the other reads these raise: dedup depends on them, so
    # a failed read must stop the job step rather than add every job again.
    def read_jobs(self) -> list[dict]:
        fn = getattr(self.store, "read_jobs", None)
        if fn is None or not self.available:
            raise RuntimeError("the Jobs tab needs the tracker (OSIVEX_SHEET_ID)")
        return fn()

    def append_jobs(self, rows: list[dict]) -> None:
        if rows:
            self.store.append_jobs(rows)

    def flush(self) -> FlushResult:
        try:
            res = self.store.flush()
        except Exception as e:  # noqa: BLE001 - the tracker must never break a run
            self.failed = str(e)[:300]
            res = FlushResult(skipped=f"not updated ({self.failed}). Nothing is lost: "
                                      "run `python run.py --sync-tracker` later.")
        self.log(res.describe())
        return res

    def _safe(self, fn) -> None:
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            if not self._warned:
                self.log(f"  WARNING: tracker: {e}")
                self._warned = True


def open_tracker(env: dict | None = None, log: Callable[[str], None] = print,
                 enabled: bool = True, read_only: bool = False) -> Tracker:
    """The tracker for this run. Never raises: any problem means a NullStore and one
    clear line in the console, and the run goes on without the sheet."""
    import os

    env = os.environ if env is None else env
    if not enabled:
        return Tracker(NullStore("--no-tracker"), log)
    sheet_id = (env.get("OSIVEX_SHEET_ID") or "").strip()
    if not sheet_id:
        return Tracker(NullStore("OSIVEX_SHEET_ID not set"), log)
    import re
    if not re.fullmatch(r"[A-Za-z0-9_-]{25,60}", sheet_id):
        # The value is never printed: describe the problem only.
        return Tracker(NullStore(
            "OSIVEX_SHEET_ID does not look like a spreadsheet id (use only the part of the "
            "sheet URL between /d/ and /edit: letters, digits, - and _)"), log)
    from osivex import google_auth as ga
    if not ga.client_path(env).exists() and not ga.token_path(env).exists():
        return Tracker(NullStore(f"OAuth client file {ga.client_path(env).name} not found "
                                 "(OSIVEX_OAUTH_CLIENT)"), log)
    try:
        from osivex.sheets import SheetsStore
        store = SheetsStore(sheet_id, lambda: ga.get_credentials(["sheets"], env=env, log=log),
                            log=log, read_only=read_only)
        store.load()
    except Exception as e:  # noqa: BLE001 - the run goes on without the tracker
        reason = str(e).replace(sheet_id, "<sheet>")[:300]
        log(f"WARNING: tracker unavailable: {reason}")
        return Tracker(NullStore(f"unavailable ({reason})"), log)
    log("Tracker: Google Sheet connected" + (" (read-only)" if read_only else ""))
    return Tracker(store, log)
