"""Follow-ups: a short second (and last) note when a sent email got no reply.

The agent cannot read the inbox (`gmail.compose` only), so it relies on the statuses
Art sets in the tracker:

    Sent        Art sent the first email. The agent stamps `sent_at` the first time
                it sees the status (once, never replaced).
    Follow-up   the agent drafted a follow-up in Gmail; Art reviews and sends it.
    Replied     set by Art. Never touched.
    Closed      set by Art, or by the agent after the last follow-up got no reply.
    Do not contact  set by Art after a "stop" reply (rule 6). That address is never
                drafted to again, for any organization.

Timing, in business days (Mon-Fri, New York date), `OSIVEX_FOLLOWUP_DAYS` (5):
- Sent, N business days after `sent_at` -> follow-up 1 is drafted, status Follow-up.
- Follow-up: each run reads that one draft from Gmail (GET, read-only). Still in
  Drafts = not sent yet, wait. Gone (404) = Art sent it or deleted it: the agent
  stamps `follow_up_sent_at`. N business days later -> the next follow-up, or, after
  `OSIVEX_FOLLOWUP_MAX` (2) follow-ups, status Closed with reason "no reply".
  (Deleted it and want no more follow-ups? Set Closed.)
- Hire-W2 and Hire-C2C never get follow-ups.

Every write to these rows goes through the tracker's compare-and-set
(`_expect_status`): if Art changed the status during the run, nothing is written.

The text comes from fixed templates (no API call), 40-70 words, used in turn. The
same checks as a first email apply (osivex/writer.py): banned words, no price, link
rules, no WCAG numbers, no exact counts, the free 3-page offer for Direct / Partner,
the same signature and the NOT READY line when the postal address is missing. A
follow-up goes into the first email's Gmail thread (`gmail_thread_id`) with
In-Reply-To / References set to the first email's Message-ID; without a stored thread
it is a new draft with "Re: <subject>" and a VERIFY note.

New follow-up drafts share the daily Gmail limit with new first emails
(osivex/gmail_drafts.py) and are made before them: they are due today.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

from osivex import output
from osivex.gmail_drafts import GmailDrafts, compose, et_date
from osivex.retry import FatalAPIError
from osivex.tracker import CLOSED, FOLLOW_UP, SENT, Tracker, now_iso, off_limits

FOLLOW_UP_TRACKS = {"Direct", "Partner", "Hire-1099"}
DAYS_ENV, MAX_ENV = "OSIVEX_FOLLOWUP_DAYS", "OSIVEX_FOLLOWUP_MAX"
DEFAULT_DAYS, DEFAULT_MAX = 5, 2
WORDS_MIN, WORDS_MAX = 40, 70

# What decide() returns.
STAMP = "stamp_sent"         # Sent seen for the first time: record sent_at
CHECK = "check_draft"        # is the last follow-up still in Gmail Drafts?
FOLLOW = "follow_up"         # draft follow-up number `number`
CLOSE = "close"              # last follow-up got no reply: Closed
WAIT = "wait"
SKIP = "skip"


@dataclass
class Config:
    days: int = DEFAULT_DAYS
    max: int = DEFAULT_MAX

    @classmethod
    def from_env(cls, env: dict | None = None, log: Callable[[str], None] = print) -> "Config":
        env = os.environ if env is None else env

        def num(name: str, default: int, low: int) -> int:
            raw = (env.get(name) or "").strip()
            if not raw:
                return default
            if raw.isdigit() and int(raw) >= low:
                return int(raw)
            log(f"WARNING: {name}={raw!r} is not a whole number >= {low}; using {default}")
            return default

        return cls(days=num(DAYS_ENV, DEFAULT_DAYS, 1), max=num(MAX_ENV, DEFAULT_MAX, 0))


def business_days_after(start: date, end: date) -> int:
    """Weekdays d with start < d <= end. Sent on Monday -> 5 on the next Monday."""
    if end <= start:
        return 0
    n, d = 0, start
    while d < end:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return n


@dataclass
class Decision:
    action: str
    why: str = ""
    number: int = 0          # the follow-up to draft (FOLLOW)
    expect: str = ""         # the status the row has now (compare-and-set)
    draft_id: str = ""       # the follow-up draft to look for (CHECK)


def _count(row: dict) -> int | None:
    raw = str(row.get("follow_up_count") or "").strip()
    if not raw:
        return 0
    return int(raw) if raw.isdigit() else None


def decide(row: dict, today: date, cfg: Config, blocked: set[str] = frozenset()) -> Decision | None:
    """What to do with one tracker row today. None: the row is not Sent / Follow-up."""
    status = (row.get("status") or "").strip()
    st = status.lower()
    if st not in (SENT.lower(), FOLLOW_UP.lower()):
        return None
    test = off_limits(row)
    if test:
        return Decision(SKIP, f"test / demo row ({test})")
    if st == SENT.lower() and not str(row.get("sent_at") or "").strip():
        return Decision(STAMP, "status Sent seen for the first time", expect=status)
    track = (row.get("track") or "").strip()
    if track not in FOLLOW_UP_TRACKS:
        return Decision(SKIP, f"no follow-ups for track {track or '(empty)'}")
    count = _count(row)
    if count is None:
        return Decision(SKIP, "follow_up_count is not a number")
    email = (row.get("email") or "").strip().lower()
    if email and email in blocked:
        return Decision(SKIP, f"{email} is on the Do not contact list")

    if st == FOLLOW_UP.lower():
        draft_id = str(row.get("follow_up_draft_id") or "").strip()
        if count == 0 or not draft_id:
            return Decision(SKIP, "Follow-up set by hand (no follow-up draft by the agent); "
                                  "set Sent to let the agent time the next step")
        if not str(row.get("follow_up_sent_at") or "").strip():
            return Decision(CHECK, f"is follow-up {count} still in Gmail Drafts?",
                            expect=status, draft_id=draft_id, number=count)
        base_col = "follow_up_sent_at"
    else:  # Sent; after a follow-up Art may have set Sent again by hand
        base_col = "sent_at"
        if count > 0:
            base_col = next((c for c in ("follow_up_sent_at", "last_follow_up_at")
                             if str(row.get(c) or "").strip()), "sent_at")
    try:
        base = et_date(row.get(base_col))
    except ValueError:
        return Decision(SKIP, f"{base_col} is not a date: {row.get(base_col)!r}")
    days = business_days_after(base, today)
    if days < cfg.days:
        return Decision(WAIT, f"{days} of {cfg.days} business days since {base_col}")
    if count >= cfg.max:
        return Decision(CLOSE, f"no reply after {count} follow-up(s)", expect=status)
    return Decision(FOLLOW, f"{days} business days since {base_col}, no reply",
                    number=count + 1, expect=status)


# ---- the text ---------------------------------------------------------------------

def _sample() -> str:
    from osivex.writer import SAMPLE_URL
    return SAMPLE_URL


# {greeting} is "Hello," or "Hi <first name>,"; {sample} the sample report link.
# NEXT: a follow-up before the last one. LAST: the last one (closes the loop).
NEXT = {
    "Direct": [
        "{greeting}\n\nI wanted to follow up on my note about the accessibility of your "
        "website. My offer still stands: I'd be glad to check 3 key pages for free and "
        "send a short written summary of what a screen reader user runs into. Here's a "
        "sample of the format: {sample}\n\nWould that be helpful?",
        "{greeting}\n\nJust bringing my earlier email back to the top of your inbox. If it "
        "would help, I can review 3 key pages of your site with a screen reader for free "
        "and send you a short plain-language summary. You can see what that looks like "
        "here: {sample}\n\nIs there someone else I should reach out to instead?",
        "{greeting}\n\nA quick follow-up on my message about your website. I know inboxes "
        "get busy, so I wanted to check once more. I'm happy to test 3 key pages for free "
        "and share a brief summary, like this sample: {sample}\n\nWould that be useful "
        "for your team?",
    ],
    "Partner": [
        "{greeting}\n\nFollowing up on my note about white-label accessibility testing for "
        "your clients. If it would help, I can check 3 key pages on one of your client "
        "sites for free, under your brand if you prefer, and send a short written summary. "
        "Here's a sample report: {sample}\n\nCould this be useful for your team?",
        "{greeting}\n\nJust bringing my earlier email back to the top of your inbox. When a "
        "client asks about screen reader testing, I can handle the manual testing behind "
        "the scenes. A free check of 3 key pages on one client site is a simple way to see "
        "the format: {sample}\n\nWould that be worth a try?",
        "{greeting}\n\nA quick follow-up on my message about accessibility testing. I know "
        "inboxes get busy, so I wanted to check once more. I'm happy to test 3 key pages "
        "on one of your client sites for free and share a brief summary, white-label if "
        "you like. Sample: {sample}\n\nWould that help your clients?",
    ],
    "Hire-1099": [
        "{greeting}\n\nI wanted to follow up on my note about manual accessibility testing. "
        "I'm available as a 1099 tester for Section 508 work, including overflow projects, "
        "with JAWS, VoiceOver and ANDI. Here's a sample of my reports: {sample}\n\n"
        "Do you bring on 1099 testers for projects like these?",
        "{greeting}\n\nJust bringing my earlier email back to the top of your inbox. If your "
        "team ever needs extra hands for Section 508 testing, I can step in as a 1099 "
        "tester. I test by hand with screen "
        "readers.\n\nWould it make sense to talk briefly?",
        "{greeting}\n\nA quick follow-up on my message about 1099 accessibility testing. I "
        "know inboxes get busy, so I wanted to check once more. I'm a DHS-certified Trusted "
        "Tester and can help with Section 508 testing, including overflow work. A sample of "
        "my reports: {sample}\n\nIs there someone else I should reach out to?",
    ],
}
LAST = {
    "Direct": [
        "{greeting}\n\nI don't want to crowd your inbox, so this will be my last note. If a "
        "free check of 3 key pages with a screen reader would ever be useful, just reply "
        "and I'll take care of it. Thank you for your time, and I wish you and your team "
        "a good week.",
        "{greeting}\n\nClosing the loop on my earlier emails about your website's "
        "accessibility. I'll stop here so I don't fill your inbox. If testing 3 key pages "
        "for free would help at some point, a one-line reply is all it takes. Thanks for "
        "reading, and all the best to you and your team.",
    ],
    "Partner": [
        "{greeting}\n\nI don't want to crowd your inbox, so this will be my last note. If "
        "your clients ever need manual accessibility testing, I'm glad to help, white-label "
        "or under my name, starting with a free check of 3 key pages. Just reply whenever "
        "it's useful. Thanks for your time.",
        "{greeting}\n\nClosing the loop on my earlier emails about accessibility testing "
        "for your clients. I'll stop here so I don't fill your inbox. If a free check of 3 "
        "key pages on a client site would help down the road, a one-line reply is all it "
        "takes. All the best to you and your team.",
    ],
    "Hire-1099": [
        "{greeting}\n\nI don't want to crowd your inbox, so this will be my last note. If "
        "you ever need a 1099 accessibility tester for Section 508 projects or overflow "
        "work, I'd be glad to help. Just reply whenever the timing is right. Thank you for "
        "your time.",
        "{greeting}\n\nClosing the loop on my earlier emails about 1099 accessibility "
        "testing. I'll stop here so I don't fill your inbox. If a project comes up where "
        "manual Section 508 testing would help, a one-line reply is all it takes. All the "
        "best to you and your team.",
    ],
}


def templates(track: str, number: int, max_follow_ups: int) -> list[str]:
    return (LAST if number >= max_follow_ups else NEXT)[track]


def greeting(contact: str | None) -> str:
    from osivex.contacts import first_name
    name = first_name(contact)
    return f"Hi {name}," if name else "Hello,"


def body_for(track: str, number: int, max_follow_ups: int, variant: int,
             contact: str | None = None) -> str:
    options = templates(track, number, max_follow_ups)
    return options[variant % len(options)].format(greeting=greeting(contact),
                                                  sample=_sample())


def subject_for(subject: str) -> str:
    s = " ".join((subject or "").split())
    return s if re.match(r"(?i)re:\s", s) else f"Re: {s}"


def review_follow_up(body: str, track: str) -> list[str]:
    """The first-email rules that apply to a follow-up. Empty list = clean."""
    from osivex import writer as w
    problems = list(w.blank_line_problems(body))
    hits = w.banned_words(body)
    if hits:
        problems.append(f"Banned words: {', '.join(hits)}")
    if w.PRICE_RE.search(body):
        problems.append("Looks like a price")
    if w.WCAG_RE.search(body):
        problems.append("WCAG number in the body")
    if w.NVDA_RE.search(body):
        problems.append("Names NVDA, which Art does not use")
    if w.SMALL_RE.search(body):
        problems.append("Calls OSIVEX small")
    counts = w.exact_counts(body)
    if counts:
        problems.append(f"Exact counts: {', '.join(counts)}")
    links = [w._norm(l) for l in w.body_links(body)]
    if [l for l in links if l != w._norm(w.SAMPLE_URL)]:
        problems.append("Links other than the sample report in the body")
    if len(links) > 1:
        problems.append(f"{len(links)} links in the body (max 1)")
    if track in w.OFFER_TRACKS and not w.has_offer(body):
        problems.append("No offer of a free check of 3 pages")
    n = w.word_count(body)
    if not WORDS_MIN <= n <= WORDS_MAX:
        problems.append(f"Body has {n} words (target {WORDS_MIN}-{WORDS_MAX})")
    return problems


def verify_items(threaded: bool, ready: bool, subject: str) -> list[str]:
    items = ["Check the inbox first: if they replied, set Replied (a \"stop\" reply: "
             "Do not contact) and delete this draft"]
    if threaded:
        items.append("Check the draft sits in the same Gmail thread as the first email")
    else:
        items.append(f"NOT in the Gmail thread (no thread id stored for the first email): "
                     f"send it as a new email \"{subject}\", or reply from the sent email "
                     f"and paste the text")
    if not ready:
        items.append("NOT READY TO SEND: add the postal address to the signature (rule 7)")
    return items


def rotation(events: list[dict]) -> dict[str, int]:
    """How many follow-ups of each kind (next / last) were drafted so far: the
    templates are used in turn across organizations."""
    out = {"next": 0, "last": 0}
    for e in events:
        if (e.get("event") or "") != "follow_up":
            continue
        m = re.search(r"\b(next|last) variant\b", e.get("details") or "")
        if m:
            out[m.group(1)] += 1
    return out


# ---- the step ---------------------------------------------------------------------

@dataclass
class FollowUpStep:
    tracker: Tracker
    gmail: GmailDrafts
    cfg: Config = field(default_factory=Config)
    today: date | None = None
    log: Callable[[str], None] = print
    out_root: Path | None = None
    now: Callable[[], str] = now_iso
    counts: dict = field(default_factory=dict)
    _turn: dict = field(default_factory=dict, repr=False)

    def run(self) -> dict:
        """Look at every row once. Queues tracker changes; the caller flushes."""
        today = self.today or et_date()
        rows = self.tracker.all_rows()
        blocked = self.gmail.blocked or self.tracker.do_not_contact()
        self._turn = rotation(self.tracker.all_events())
        for row in rows:
            d = decide(row, today, self.cfg, blocked)
            if d is None:
                continue
            org = (row.get("org") or "").strip()
            self._one(org, row, d)
        return self.counts

    def _one(self, org: str, row: dict, d: Decision) -> None:
        url = (row.get("url") or "").strip()
        if d.action == STAMP:
            ts = self.now()
            self.tracker.record(
                {"org": org, "url": url, "_expect_status": d.expect, "sent_at": ts},
                {"timestamp": ts, "org": org, "url": url, "event": "sent",
                 "details": "status Sent seen: sent_at recorded"})
            self.log(f"  {org}: Sent seen, sent_at recorded")
            return self._add("sent_at stamped")
        if d.action in (WAIT, SKIP):
            if d.action == SKIP:
                self.log(f"  {org}: no follow-up: {d.why}")
            return self._add("waiting" if d.action == WAIT else "skipped")
        if d.action == CHECK:
            return self._check(org, url, row, d)
        if d.action == CLOSE:
            ts = self.now()
            self.tracker.record(
                {"org": org, "url": url, "_expect_status": d.expect, "status": CLOSED,
                 "reason": f"no reply after {_count(row)} follow-up(s)"},
                {"timestamp": ts, "org": org, "url": url, "event": "closed",
                 "details": d.why})
            self.log(f"  {org}: Closed ({d.why})")
            return self._add("closed")
        return self._follow_up(org, url, row, d)

    def _check(self, org: str, url: str, row: dict, d: Decision) -> None:
        client = self.gmail.client()
        if client is None:
            return self._add("not checked (Gmail off)")
        try:
            still = client.draft_exists(d.draft_id)
        except FatalAPIError as e:
            if e.status in (401, 403):
                self.gmail.disable(str(e)[:200])
            self.log(f"  {org}: could not read follow-up draft: {str(e)[:150]}")
            return self._add("not checked (Gmail error)")
        except Exception as e:  # noqa: BLE001 - Gmail never stops a run
            self.log(f"  {org}: could not read follow-up draft: {str(e)[:150]}")
            return self._add("not checked (Gmail error)")
        if still:
            note = (f"follow-up {d.number} is still in Gmail Drafts: send it, or delete it "
                    f"and set Closed")
            self.tracker.update_row({"org": org, "url": url, "_expect_status": d.expect,
                                     "reason": note})
            self.log(f"  {org}: {note}")
            return self._add("follow-up not sent yet")
        ts = self.now()
        self.tracker.update_row({"org": org, "url": url, "_expect_status": d.expect,
                                 "follow_up_sent_at": ts,
                                 "reason": f"follow-up {d.number} sent (gone from Drafts); "
                                           f"waiting for a reply"})
        self.log(f"  {org}: follow-up {d.number} is gone from Drafts (sent or deleted)")
        return self._add("follow-up seen sent")

    def _follow_up(self, org: str, url: str, row: dict, d: Decision) -> None:
        from osivex.gmail import build_raw, draft_link, new_message_id
        from osivex.pipeline import check_email
        from osivex.writer import signature_for

        track = (row.get("track") or "").strip()
        to = (row.get("email") or "").strip()
        if not to or check_email(to, row.get("email_source")) is not None:
            self.log(f"  {org}: follow-up due, but no published email with its source "
                     f"in the tracker")
            return self._add("skipped")
        if not (row.get("subject") or "").strip():
            self.log(f"  {org}: follow-up due, but the tracker has no subject of the first "
                     f"email (run `python run.py --sync-tracker` on the Mac that made it, "
                     f"or type it in the subject column)")
            return self._add("skipped")
        if self.gmail.remaining() <= 0:
            self.log(f"  {org}: follow-up {d.number} deferred: daily Gmail limit reached")
            return self._add("deferred (limit)")
        client = self.gmail.client()
        if client is None:
            return self._add("skipped (Gmail off)")

        kind = "last" if d.number >= self.cfg.max else "next"
        variant = self._turn.get(kind, 0)
        body = body_for(track, d.number, self.cfg.max, variant, row.get("contact"))
        problems = review_follow_up(body, track)
        if problems:  # the templates are tested; this is a guard, never a draft
            self.log(f"  {org}: follow-up text failed checks: {'; '.join(problems)}")
            return self._add("failed checks")
        subject = subject_for(row.get("subject") or "")
        _, text, ready = compose({"body": body, "signature": signature_for(track)})
        thread = (row.get("gmail_thread_id") or "").strip()
        first_id = (row.get("gmail_message_id") or "").strip() or None
        raw = build_raw(to, subject, text, message_id=new_message_id(), in_reply_to=first_id)
        threaded = bool(thread)
        try:
            try:
                res = client.create_draft(raw, thread_id=thread or None)
            except FatalAPIError as e:
                if not thread or e.status not in (400, 404):
                    raise
                # The thread is gone (deleted in Gmail): a new draft, not threaded.
                threaded = False
                res = client.create_draft(raw)
        except FatalAPIError as e:
            if e.status in (401, 403):
                self.gmail.disable(str(e)[:200])
            self.log(f"  {org}: follow-up draft failed: {str(e)[:150]}")
            return self._add("failed")
        except Exception as e:  # noqa: BLE001 - Gmail never stops a run
            self.log(f"  {org}: follow-up draft failed: {str(e)[:150]}")
            return self._add("failed")

        self.gmail.created += 1
        self._turn[kind] = variant + 1
        draft_id = str(res.get("id") or "")
        msg = str((res.get("message") or {}).get("id") or "")
        ts = self.now()
        checks = verify_items(threaded, ready, subject)
        note = (f"follow-up {d.number} drafted in Gmail "
                f"({'same thread' if threaded else 'NOT in the thread'}); VERIFY: no reply "
                f"yet{'' if ready else '; NOT READY: postal address'}")
        dir_ = output.target_dir(org, self.out_root)  # a copy for the run artifact
        (dir_ / f"follow-up-{d.number}.txt").write_text(
            f"SUBJECT: {subject}\nTO: {to}\nGMAIL: {draft_link(msg) if msg else ''}\n\n"
            f"{text}\n---- VERIFY BEFORE SENDING (not part of email) ----\n"
            + "\n".join(f"[ ] {c}" for c in checks) + "\n", encoding="utf-8")
        self.tracker.record(
            {"org": org, "url": url, "_expect_status": d.expect, "status": FOLLOW_UP,
             "follow_up_count": str(d.number), "last_follow_up_at": ts,
             "follow_up_draft_id": draft_id, "follow_up_sent_at": "", "reason": note},
            {"timestamp": ts, "org": org, "url": url, "event": "follow_up",
             "details": f"follow-up {d.number} drafted {draft_id}; {kind} variant "
                        f"{variant % len(templates(track, d.number, self.cfg.max)) + 1}; "
                        f"{'in thread' if threaded else 'not threaded'}"
                        f"{'' if ready else '; not ready: postal address'}"})
        self.log(f"  {org}: {note}")
        return self._add("drafted")

    def _add(self, what: str) -> None:
        self.counts[what] = self.counts.get(what, 0) + 1

    def describe(self) -> str:
        parts = [f"{v} {k}" for k, v in sorted(self.counts.items())]
        return "Follow-ups: " + (", ".join(parts) or "nothing due")
