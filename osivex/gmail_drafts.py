"""Gmail step: turn a finished draft into a draft in Gmail Drafts of info@osivex.com.

Art reviews it there, verifies the findings in ANDI and sends it by hand. Nothing is
ever sent (osivex/gmail.py allows only create / update a draft).

Which targets (`decide`, a pure function):
- tracker status for this run is `Drafted` (Direct / Partner with a video, Hire-1099);
  `Needs video` waits until the video link is added and the draft is regenerated;
- never Hire-W2 (sent by hand from Art's personal Gmail), never Hire-C2C (rule 14);
- never when the row's status in the sheet is Art's (Ready to send, Sent, Replied,
  Follow-up, Closed, or anything typed by hand): the draft is not touched.

One Gmail draft per target. Its id is kept in the tracker (`gmail_draft_id`) and in
out/<org>/gmail-draft.json. When one exists it is kept as it is, because Art may have
edited it; only `--regen` replaces it, and only when the tracker can be read (so a
draft already sent is never recreated). A draft that is gone from Gmail (sent or
deleted) is never recreated automatically.

The message: plain text, From info@osivex.com, To only the address the organization
published (from targets.csv or the tracker, with its source URL), else no To. Subject,
body and signature exactly as the Writer produced them (out/<org>/email.json). When
the signature has no postal address (CAN-SPAM, rule 7) the body starts with
NOT_READY and the tracker reason says so.

At most OSIVEX_GMAIL_DAILY_LIMIT (default 5) new drafts per calendar day in
New York time (rule 3), counted across runs from the tracker's Events tab
(`drafted_gmail` "created ..." and `follow_up` events) plus this run; new first
emails and follow-ups (osivex/followups.py) share it. The rest wait for
`python run.py --gmail-pending` or the next day. A Gmail failure never stops the
run: the status stays Drafted and the reason says what failed.

A first email gets our own Message-ID; its Gmail thread id, that Message-ID and the
subject go to the tracker so a follow-up can be drafted in the same thread, even on a
fresh cloud runner with no out/.

Rule 6: an address on a `Do not contact` row (any organization) is never drafted to.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Callable

from osivex import output
from osivex.gmail import MAILBOX
from osivex.pipeline import GMAIL_TRACKS, check_email
from osivex.retry import FatalAPIError
from osivex.tracker import DRAFTED, Tracker, now_iso, off_limits, status_rank
from osivex.writer import has_postal_address

NOT_READY = "[NOT READY TO SEND: add postal address]"
DEFAULT_LIMIT = 5
LIMIT_ENV = "OSIVEX_GMAIL_DAILY_LIMIT"
TZ = "America/New_York"  # the "day" of the daily limit and of follow-up timing


def et_date(ts: str | datetime | None = None) -> date:
    """The New York calendar date of an ISO timestamp (now when None)."""
    from zoneinfo import ZoneInfo
    if ts is None:
        dt = datetime.now(ZoneInfo(TZ))
    elif isinstance(ts, datetime):
        dt = ts
    else:
        dt = datetime.fromisoformat(str(ts).strip().replace("Z", "+00:00"))
    if dt.tzinfo is None:
        from datetime import timezone
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(ZoneInfo(TZ)).date()


def counts_toward_limit(event: dict) -> bool:
    """A new Gmail draft: a first email created (not replaced) or a follow-up."""
    name = (event.get("event") or "").strip()
    details = (event.get("details") or "").strip().lower()
    return (name == "drafted_gmail" and details.startswith("created")) or \
        (name == "follow_up" and "drafted" in details)


def drafts_on(events: list[dict], day: date) -> int:
    """New Gmail drafts recorded in the Events tab on `day` (New York time)."""
    n = 0
    for e in events:
        if not counts_toward_limit(e):
            continue
        try:
            if et_date(e.get("timestamp")) == day:
                n += 1
        except ValueError:
            continue  # a timestamp typed by hand
    return n

# What decide() returns: the action, and why (for the console and the reason).
CREATE, UPDATE, KEEP, SKIP = "create", "update", "keep", "skip"


def decide(track: str, new_status: str, sheet_status: str | None, existing_id: str,
           regen: bool, tracker_available: bool) -> tuple[str, str]:
    if track not in GMAIL_TRACKS:
        why = ("Hire-W2 is sent by hand from the personal Gmail" if track == "Hire-W2"
               else f"no Gmail drafts for track {track}")
        return SKIP, why
    if (new_status or "").lower() != DRAFTED.lower():
        return SKIP, f"status {new_status}, not {DRAFTED}"
    if status_rank(sheet_status) == -1:
        return SKIP, f"status in the tracker is {sheet_status!r} (yours): not touched"
    if existing_id:
        if not regen:
            return KEEP, "Gmail draft kept as it is (--regen replaces it)"
        if not tracker_available:
            return KEEP, ("Gmail draft kept: --regen needs the tracker, to be sure the "
                          "draft was not sent")
        return UPDATE, "Gmail draft replaced (--regen)"
    return CREATE, "Gmail draft created"


def compose(email: dict) -> tuple[str, str, bool]:
    """(subject, text, ready). Not ready = no postal address in the signature."""
    signature = email.get("signature") or ""
    text = f"{(email.get('body') or '').strip()}\n\n{signature.strip()}\n"
    ready = has_postal_address(signature)
    if not ready:
        text = f"{NOT_READY}\n\n{text}"
    return email.get("subject") or "", text, ready


def recipient(email: dict, row: dict | None) -> str | None:
    """The published address: from the target (email.json), else from the tracker row.
    Never built or guessed; an address without its source URL is not used."""
    for src in (email, row or {}):
        addr = (src.get("email") or "").strip()
        source = (src.get("email_source") or "").strip()
        if addr and check_email(addr, source) is None:
            return addr
    return None


def _note(why: str, ready: bool, to: str | None) -> str:
    """What the tracker reason says about a Gmail draft."""
    notes = [why]
    if not ready:
        notes.append("NOT READY TO SEND: add postal address")
    if not to:
        notes.append("no To: add the email the organization published")
    return " — ".join(notes)


def limit_from_env(env: dict | None = None, log: Callable[[str], None] = print) -> int:
    env = os.environ if env is None else env
    raw = (env.get(LIMIT_ENV) or "").strip()
    if not raw:
        return DEFAULT_LIMIT
    if raw.isdigit():
        return int(raw)
    log(f"WARNING: {LIMIT_ENV}={raw!r} is not a number; using {DEFAULT_LIMIT}")
    return DEFAULT_LIMIT


@dataclass
class GmailDrafts:
    """The Gmail step for one run. `client_factory` returns a signed-in GmailClient;
    it is called once, at the first target that needs Gmail."""
    client_factory: Callable[[], object] | None
    limit: int = DEFAULT_LIMIT
    regen: bool = False
    log: Callable[[str], None] = print
    out_root: Path | None = None
    disabled: str = ""             # non-empty: Gmail is off for this run, and why
    created: int = 0               # new drafts this run (first emails and follow-ups)
    used_today: int = 0            # new drafts earlier today, from the Events tab
    blocked: set = field(default_factory=set)  # Do not contact addresses (rule 6)
    counts: dict = field(default_factory=dict)
    _client: object = field(default=None, repr=False)

    # -- connection --------------------------------------------------------------
    def client(self):
        if self.disabled:
            return None
        if self._client is None:
            try:
                c = self.client_factory()
                box = c.mailbox().strip().lower()
            except Exception as e:  # noqa: BLE001 - Gmail never stops a run
                return self.disable(f"not connected ({str(e)[:200]})")
            if box != MAILBOX:
                # The other address is not printed: it may be a personal account.
                return self.disable(f"signed in to another mailbox, not {MAILBOX}; "
                                    "no Gmail drafts made")
            self._client = c
            self.log(f"Gmail: connected to {MAILBOX} (drafts only)")
        return self._client

    def remaining(self) -> int:
        """New drafts still allowed today (first emails and follow-ups together)."""
        return max(0, self.limit - self.used_today - self.created)

    def use_tracker(self, tracker: Tracker, today: date | None = None) -> None:
        """Read today's count and the Do not contact list from the tracker."""
        self.blocked = tracker.do_not_contact()
        self.used_today = drafts_on(tracker.all_events(), today or et_date())
        if self.used_today:
            self.log(f"Gmail: {self.used_today} new draft(s) already made today; "
                     f"{self.remaining()} left of {self.limit} ({LIMIT_ENV})")

    def disable(self, why: str):
        self.disabled = why
        self.log(f"Gmail skipped: {why}")
        return None

    # -- one target ----------------------------------------------------------------
    def after_target(self, tracker: Tracker, org: str, url: str, track: str,
                     new_status: str, summary: dict) -> str:
        """Create / update / keep the Gmail draft for a processed target and queue the
        tracker update. Returns the action taken (for tests and counts)."""
        if self.disabled:
            return self._count(SKIP)  # said once, when Gmail was switched off
        email_dir = summary.get("email_dir")
        email = output.read_json(Path(email_dir), output.EMAIL_FILE) if email_dir else None
        if track in GMAIL_TRACKS and new_status == DRAFTED and email is None:
            return self._count(SKIP)  # no Writer output (an old run): nothing to send to Gmail
        row = tracker.current(org, url)
        test = off_limits(row, url)
        if test:
            if track in GMAIL_TRACKS and new_status == DRAFTED:
                self.log(f"  Gmail: not drafted: test / demo row ({test})")
            return self._count("test")
        local = output.read_json(Path(email_dir), output.GMAIL_FILE) if email_dir else None
        existing = ((row or {}).get("gmail_draft_id") or (local or {}).get("draft_id") or "")
        action, why = decide(track, new_status, (row or {}).get("status"), existing.strip(),
                             self.regen, tracker.available)
        if action == SKIP:
            if track in GMAIL_TRACKS and new_status == DRAFTED:
                self.log(f"  Gmail: {why}")
            return self._count(SKIP)
        base = summary.get("reason") or ""
        if action == KEEP:
            # The tracker reason must keep saying what the kept draft still needs.
            note = _note(why, (local or {}).get("ready_to_send", True),
                         (local or {}).get("to", "x"))
            self.log(f"  Gmail: {note}")
            self._queue(tracker, org, url, f"{base}; {note}" if base else note)
            return self._count("kept")
        to = recipient(email, row)
        if to and to.lower() in self.blocked:
            note = f"not drafted: {to} is on the Do not contact list"
            self.log(f"  Gmail: {note}")
            self._queue(tracker, org, url, f"{base}; {note}" if base else note)
            return self._count("blocked")
        if action == CREATE and self.remaining() <= 0:
            note = (f"Gmail draft deferred: limit of {self.limit} new drafts per day "
                    f"({LIMIT_ENV}); run `python run.py --gmail-pending` later")
            self.log(f"  {note}")
            self._queue(tracker, org, url, f"{base}; {note}" if base else note)
            return self._count("deferred")
        c = self.client()
        if c is None:
            return self._count(SKIP)

        from osivex.gmail import build_raw, draft_link, new_message_id
        subject, text, ready = compose(email)
        message_id = ((row or {}).get("gmail_message_id") or (local or {}).get(
            "message_id_header") or "").strip() or new_message_id()
        raw = build_raw(to, subject, text, message_id=message_id)
        try:
            res = c.create_draft(raw) if action == CREATE else c.update_draft(existing, raw)
        except FatalAPIError as e:
            if action == UPDATE and e.status == 404:
                note = ("Gmail draft not replaced: it is no longer in Gmail (sent or "
                        "deleted). Clear gmail_draft_id to make a new one")
            else:
                note = f"Gmail draft failed: {str(e)[:150]}"
                if e.status in (401, 403):
                    self.disable(str(e)[:200])
            return self._failed(tracker, org, url, base, note)
        except Exception as e:  # noqa: BLE001 - Gmail never stops a run
            return self._failed(tracker, org, url, base, f"Gmail draft failed: {str(e)[:150]}")

        draft_id = str(res.get("id") or existing)
        gmail_msg = str((res.get("message") or {}).get("id") or "")
        thread_id = str((res.get("message") or {}).get("threadId")
                        or (row or {}).get("gmail_thread_id") or "")
        link = draft_link(gmail_msg) if gmail_msg else ""
        if action == CREATE:
            self.created += 1
        ts = now_iso()
        if email_dir:
            output.write_json(Path(email_dir), output.GMAIL_FILE, {
                "draft_id": draft_id, "message_id": gmail_msg, "link": link,
                "thread_id": thread_id, "message_id_header": message_id,
                "subject": subject, "mailbox": MAILBOX, "to": to or "", "ready_to_send": ready,
                "created_at": (local or {}).get("created_at") or ts, "updated_at": ts})
        note = _note(why, ready, to)
        self.log(f"  {note}")
        tracker.record(
            {"org": org, "url": url, "status": DRAFTED,
             "reason": f"{base}; {note}" if base else note,
             "gmail_draft_id": draft_id, "gmail_draft_link": link,
             "gmail_thread_id": thread_id, "gmail_message_id": message_id,
             "subject": subject},
            {"timestamp": ts, "org": org, "url": url, "event": "drafted_gmail",
             "details": f"{'created' if action == CREATE else 'replaced'} {draft_id}"
                        f"{'' if ready else '; not ready: postal address'}"
                        f"{'' if to else '; no To'}"})
        return self._count("created" if action == CREATE else "updated")

    def _failed(self, tracker, org, url, base, note) -> str:
        self.log(f"  {note}")
        self._queue(tracker, org, url, f"{base}; {note}" if base else note)
        return self._count("failed")

    @staticmethod
    def _queue(tracker: Tracker, org: str, url: str, reason: str) -> None:
        tracker.update_row({"org": org, "url": url, "status": DRAFTED,
                            "reason": reason[:500]})

    def _count(self, action: str) -> str:
        self.counts[action] = self.counts.get(action, 0) + 1
        return action

    def describe(self) -> str:
        """One summary line, or "" when Gmail was off (already said once)."""
        if self.disabled and not any(k != SKIP for k in self.counts):
            return ""
        parts = [f"{v} {k}" for k, v in sorted(self.counts.items()) if k != SKIP]
        return "Gmail drafts: " + (", ".join(parts) or "nothing to do")



def open_gmail(env: dict | None = None, log: Callable[[str], None] = print,
               enabled: bool = True, regen: bool = False) -> GmailDrafts:
    """The Gmail step for this run. Never raises and never signs in here: the sign-in
    happens at the first target that needs Gmail. Off → one line in the console."""
    env = os.environ if env is None else env
    limit = limit_from_env(env, log)
    if not enabled:
        g = GmailDrafts(None, limit, regen, log)
        g.disable("--no-gmail")
        return g
    from osivex import google_auth as ga
    if not ga.client_path(env).exists() and not ga.token_path(env).exists():
        g = GmailDrafts(None, limit, regen, log)
        g.disable(f"not configured (no OAuth client {ga.client_path(env).name} or token "
                  f"{ga.token_path(env).name})")
        return g

    def factory():
        from osivex.gmail import open_client
        return open_client(ga.get_credentials(["gmail"], env=env, log=log), log=log)

    return GmailDrafts(factory, limit, regen, log)


def pending(tracker: Tracker, gmail: GmailDrafts, root: Path | None = None,
            log: Callable[[str], None] = print) -> int:
    """`run.py --gmail-pending`: Gmail drafts still owed from earlier runs (limit
    reached, Gmail failed, Gmail not set up yet), made from out/<org>/email.json without
    running the checker or the Writer again. Targets that already have a Gmail draft
    are kept. Needs the tracker: without it the status of a row (maybe already Sent)
    cannot be checked. Returns the number of targets looked at."""
    from osivex.runlog import RUN_LOG, target_key
    from osivex.tracker import sheet_status
    from osivex.tracker_sync import target_records

    if not tracker.available:
        log("Gmail pending: the tracker is needed (OSIVEX_SHEET_ID), to be sure no row "
            "was already sent; nothing done.")
        return 0
    root = root or output.OUT
    latest: dict[str, dict] = {}
    for rec in target_records(root / RUN_LOG):
        if rec.get("mode", "full") == "full":
            latest[target_key(rec.get("org", ""), rec.get("url"))] = rec
    n = 0
    for rec in latest.values():
        if rec.get("status") != "ok":
            continue
        org, url = rec.get("org", ""), rec.get("url", "")
        d = root / output.slug(org)
        email = output.read_json(d, output.EMAIL_FILE)
        if email is None:
            continue
        n += 1
        track = email.get("track") or ""
        status = sheet_status("ok", track=track, has_video=bool(email.get("video")))
        log(f"=== {org} ===")
        gmail.after_target(tracker, org, url, track, status,
                           {"reason": rec.get("reason", ""), "email_dir": str(d)})
    log(f"Gmail pending: {n} drafted target(s) in {RUN_LOG}")
    line = gmail.describe()
    if line:
        log(line)
    tracker.flush()
    return n
