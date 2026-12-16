"""The contact step of a run: when to search, what to keep, what to record.

- Runs only for a target with a url and no address: an email in targets.csv or in
  the tracker row (typed by Art) is never replaced, and no search is made.
- A found contact is saved in out/<org-slug>/contact.json and reused by later runs
  without calling the model. A not-found result is not retried by a normal run (it
  costs tokens); `run.py --find-contacts` retries it.
- Only empty fields are filled: email, email_source, contact (the name, if Art has
  none) and contact_role.
- A candidate (an address on another domain, contact_candidate) fills nothing: the
  draft has no To, the VERIFY checklist and the tracker reason name the candidate, and
  Art types it into the email column himself once he has confirmed it.
- Every tool call goes to out/run-log.jsonl as a `contact_tool` line; the result as a
  `contact` line with status contact_found / contact_not_found.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from osivex import output
from osivex.contacts import CANDIDATE, FOUND, NOT_FOUND, OBFUSCATED, ROLES, ContactResult

CONTACT_FILE = "contact.json"
NO_CONTACT = "no contact found"
CANDIDATE_NOTE = "contact candidate, needs review"
NO_CONTACT_RE = re.compile(r"(?:;\s*)?(?:no contact found|contact candidate, needs review): "
                           r"[^;]*")


def reason_with_contact(base: str, res: ContactResult | None) -> str:
    """The tracker reason: the target's reason plus "no contact found: <why>" when the
    search failed; an older "no contact found" note is replaced or removed."""
    base = NO_CONTACT_RE.sub("", base or "").strip().strip(";").strip()
    if res is None or res.found:
        return base
    if res.candidate:
        note = (f"{CANDIDATE_NOTE}: {res.email} on {res.email_source} is on another "
                f"domain, confirm it and type it into the email column")
    else:
        note = f"{NO_CONTACT}: {res.reason}"
    return f"{base}; {note}" if base else note


def verify_items(res: ContactResult) -> list[str]:
    """Lines for the VERIFY checklist of the draft."""
    if res.found:
        who = f"{res.contact}, " if res.contact else ""
        items = [f"Recipient found by the contact finder: {res.email} ({who}"
                 f"{ROLES.get(res.role or 'unknown')}) on {res.email_source} — open the page "
                 f"and confirm it is the right person before sending"]
        if OBFUSCATED in res.flags:
            items.append(f"The page writes this address obfuscated (\"name [at] domain [dot] "
                         f"tld\"); compare {res.email} with the page letter by letter")
        return items + [f"Contact finder: {n}" for n in res.notes
                        if not n.startswith("the page writes the address obfuscated")]
    if res.candidate:
        who = f"{res.contact}, " if res.contact else ""
        return [f"Candidate recipient on ANOTHER domain (third_party_domain): {res.email} "
                f"({who}{ROLES.get(res.role or 'unknown')}) on {res.email_source} — NOT put "
                f"in To. Open the page, confirm the organization itself lists it as its "
                f"contact, then type it into the tracker's email column"] + \
            [f"Contact finder: {n}" for n in res.notes]
    return [f"Contact finder: {NO_CONTACT}: {res.reason} — look for the address by hand"]


def read_saved(d: Path) -> ContactResult | None:
    data = output.read_json(d, CONTACT_FILE)
    return ContactResult.from_dict(data) if data else None


def save(d: Path, org: str, url: str, res: ContactResult, timestamp: str) -> None:
    output.write_json(d, CONTACT_FILE, {"org": org, "url": url, "timestamp": timestamp,
                                        **res.to_dict()})


class ContactStep:
    """One per run. `finder` is an osivex.finder.Finder (or a test stand-in)."""

    def __init__(self, finder, tracker=None, log: Callable[[str], None] = print):
        self.finder = finder
        self.tracker = tracker
        self.log = log
        self.skipped: dict[str, int] = {}
        self.reused = 0

    def _skip(self, why: str) -> tuple[None, str]:
        self.skipped[why] = self.skipped.get(why, 0) + 1
        return None, why

    def apply(self, t, d: Path, rl, *, retry_not_found: bool = False,
              refind: bool = False) -> tuple[ContactResult | None, str]:
        """Search (or reuse) a contact for target `t` and fill its empty fields.
        Returns (result, "") or (None, why no search was needed).

        `refind` searches again even when an earlier search found a contact; the
        tracker email then counts as the agent's own only while it still equals that
        earlier result. A new miss keeps the earlier contact."""
        org = t.org or t.name
        if t.recipient:
            return self._skip("email set by hand")
        prev = read_saved(d)
        row = self.tracker.current(org, t.url) if self.tracker is not None else None
        sheet_email = (row or {}).get("email", "").strip().lower()
        agents_own = bool(refind and prev is not None and prev.found
                          and sheet_email == (prev.email or "").lower())
        if sheet_email and not agents_own:
            return self._skip("email set by hand in the tracker")
        if not t.url:
            return self._skip("no url")
        if prev is not None and not refind and (prev.found or not retry_not_found):
            res = prev
            self.reused += 1
            if not prev.found:
                res.reason = f"{prev.reason} (earlier run; retry with --find-contacts)"
            rl.step(org, t.url, "contact", res.status, f"from an earlier run: {res.reason}")
            self.log(f"  Contact (earlier run): {self._line(res)}")
        else:
            self.log(f"  Looking for a contact on {t.url} ...")
            res = self.finder.find(org, t.url, t.segment)
            for s in res.trace:
                rl.step(org, s.get("arg") or t.url, "contact_tool", s["status"],
                        f"{s['step']}. {s['tool']}: {s['note']} (tokens {s['tokens']})")
            rec = rl.step(org, t.url, "contact", res.status,
                          f"{res.reason}; {res.steps} steps, {res.pages} pages, "
                          f"{res.input_tokens + res.output_tokens} tokens",
                          res.seconds or None)
            if refind and prev is not None and prev.found and not res.found:
                self.log(f"  Contact: {self._line(res)}; earlier result kept")
                res = prev
                res.notes = [n for n in res.notes if not n.startswith("re-search")] + \
                    ["re-search found nothing better; earlier result kept"]
            else:
                save(d, org, t.url, res, rec["timestamp"])
                self.log(f"  Contact: {self._line(res)}")
        if res.found:
            t.email, t.email_source = res.email, res.email_source
            if not t.contact and res.contact:
                t.contact = res.contact
        return res, ""

    @staticmethod
    def _line(res: ContactResult) -> str:
        if res.candidate:
            return (f"candidate {res.email} on another domain, needs review (not filled in); "
                    f"on {res.email_source}")
        if res.found:
            who = f"{res.contact}, " if res.contact else ""
            return f"{res.email} ({who}{ROLES.get(res.role or 'unknown')}) on {res.email_source}"
        return f"{NO_CONTACT}: {res.reason}"

    def describe(self) -> str:
        line = self.finder.hit_rate() if self.finder is not None else ""
        extra = [f"{v} {k}" for k, v in sorted(self.skipped.items())]
        if self.reused:
            extra.append(f"{self.reused} from earlier runs")
        return line + (f"; not searched: {', '.join(extra)}" if extra else "")


def contact_outcome(org: str, url: str, res: ContactResult, *, current: dict | None = None,
                    find_only: bool = False, timestamp: str | None = None,
                    previous: ContactResult | None = None) -> tuple[dict, dict]:
    """(tracker row, event) for a contact result. The row fills empty fields only
    (tracker merge rules). In --find-contacts mode the row also refreshes `reason`
    with "no contact found: <why>"; that needs the current agent status, so a row
    Art owns (Sent, Replied...) keeps its reason and only gets the event."""
    from osivex.tracker import status_rank
    ts = timestamp or datetime.now(timezone.utc).isoformat(timespec="seconds")
    row: dict = {"org": org, "url": url or ""}
    if res.found:
        row.update(email=res.email, email_source=res.email_source,
                   contact_role=ROLES.get(res.role or "unknown"))
        if res.contact:
            row["contact"] = res.contact
        if previous is not None and previous.found:  # cells the agent itself filled
            row["_agent_old"] = {"email": previous.email,
                                 "email_source": previous.email_source,
                                 "contact_role": ROLES.get(previous.role or "unknown"),
                                 "contact": previous.contact or ""}
    if find_only and current is not None:
        st = (current.get("status") or "").strip()
        new_reason = reason_with_contact(current.get("reason") or "", res)
        rank = status_rank(st)
        if rank is not None and rank >= 0 and new_reason != (current.get("reason") or ""):
            row.update(status=st, reason=new_reason)
    if res.found or res.candidate:
        details = f"{ROLES.get(res.role or 'unknown')}: {res.email} on {res.email_source}"
        if res.contact:
            details += f" ({res.contact})"
        if res.candidate:
            details = f"needs review, another domain — {details}"
    else:
        details = res.reason
    kind = FOUND if res.found else CANDIDATE if res.candidate else NOT_FOUND
    event = {"timestamp": ts, "org": org, "url": url or "",
             "event": kind, "details": details[:500]}
    return row, event
