"""`run.py --daily`: one unattended run, made for GitHub Actions on a schedule.

The runner starts empty every time, so the tracker sheet is the source of truth for
state. Everything a later run needs is in the sheet (statuses, sent_at, follow-up
counts, Gmail draft / thread / Message-ID, subject, video link) or in Gmail itself;
out/ is only a copy of this run's work for the workflow artifact.

Steps, in this order:
1. sync      open the sheet (required: without it the run fails), read the Do not
             contact list and today's Gmail draft count, and sign in to Gmail
             (required too: an expired sign-in fails the run, so GitHub emails Art).
2. follow-ups  sent_at for new Sent rows, follow-ups that are due, Closed after the
             last one (osivex/followups.py). Written to the sheet right away.
3. contacts  rows that already have a draft but no email and were never searched:
             one contact search each (at most OSIVEX_DAILY_MAX_CONTACTS).
3b. orgs     the org finder (Stage 6, osivex/org_finder.py): new Florida organizations
             from public sources, verified, added as `To research` (at most
             OSIVEX_ORG_FINDER_DAILY; 0 turns the step off) or needs_manual. Written to
             the sheet right away; the new To research rows are researched in step 4
             of the same run. A failure here is reported at the end (exit 1) but does
             not stop step 4.
3c. jobs     the job finder (Stage 7, osivex/jobs.py): relevant jobs from USAJOBS and
             public company boards appended to the Jobs tab (at most OSIVEX_JOBS_DAILY;
             0 turns the step off), and subcontractor companies added as Hire-1099
             `To research` rows, researched in step 4 of the same run. On Mondays the
             summary lists the companies without a public feed, to check by hand. A
             failure (or a refused USAJOBS key) is reported at the end (exit 1).
4. targets   rows with status `To research` (or `Needs video` with a video link) from
             the sheet, top to bottom: check, Writer, contact search, Gmail draft. At
             most OSIVEX_DAILY_MAX_TARGETS, and none once today's Gmail limit is used
             up (a draft made now could not be stored for tomorrow: out/ is gone).
5. summary   a few lines for the job log.

The sheet is flushed after every step, so a crash later never loses the record of a
Gmail draft already made (a repeated follow-up would be the result).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date
from typing import Callable

from osivex.contact_step import ContactStep, contact_outcome
from osivex.contacts import ContactResult
from osivex.gmail_drafts import GmailDrafts, et_date
from osivex.pipeline import CHECKER_TRACKS, Target, process, target_from_row
from osivex.retry import FatalAPIError
from osivex.runlog import RunLog
from osivex.tracker import (DRAFTED, NEEDS_VIDEO, TO_RESEARCH, Tracker, off_limits,
                            row_key, sheet_status)

TARGETS_ENV, CONTACTS_ENV, PAGES_ENV = ("OSIVEX_DAILY_MAX_TARGETS",
                                        "OSIVEX_DAILY_MAX_CONTACTS", "OSIVEX_DAILY_MAX_PAGES")
STEPS = ("sync", "follow-ups", "contacts", "orgs", "jobs", "targets", "summary")


class DailyError(RuntimeError):
    """The daily run cannot do its job (tracker or Gmail unavailable). Fails the job."""


@dataclass
class DailyConfig:
    max_targets: int = 10
    max_contacts: int = 5
    max_pages: int = 3

    @classmethod
    def from_env(cls, env: dict | None = None, log: Callable[[str], None] = print):
        env = os.environ if env is None else env
        c = cls()
        for name, attr, low in ((TARGETS_ENV, "max_targets", 0),
                                (CONTACTS_ENV, "max_contacts", 0), (PAGES_ENV, "max_pages", 1)):
            raw = (env.get(name) or "").strip()
            if not raw:
                continue
            if raw.isdigit() and int(raw) >= low:
                setattr(c, attr, int(raw))
            else:
                log(f"WARNING: {name}={raw!r} is not a whole number >= {low}; "
                    f"using {getattr(c, attr)}")
        return c


@dataclass
class DailyResult:
    steps: list[str] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    targets: list[dict] = field(default_factory=list)


def record_result(tracker: Tracker, t: Target, url: str, s: dict, mode: str,
                  gmail: GmailDrafts | None = None) -> None:
    """Tracker outcome, contact result and Gmail draft for one processed target."""
    org = t.org or t.name
    tracker.record_outcome(org, url, s, mode=mode, track=t.track, has_video=bool(t.video))
    if s.get("contact"):
        tracker.record(*contact_outcome(org, url, ContactResult.from_dict(s["contact"]),
                                        timestamp=s.get("timestamp") or None))
    if gmail is not None and mode == "full":
        status = sheet_status(s.get("status", "failed"), mode=mode, track=t.track,
                              has_video=bool(t.video))
        gmail.after_target(tracker, org, url, t.track, status, s)


def _status(row: dict) -> str:
    return (row.get("status") or "").strip().lower()


def new_target_rows(rows: list[dict]) -> list[dict]:
    """Rows to research today: `To research`, or `Needs video` once Art added the video
    link (the draft is made again, now with the video)."""
    return [r for r in rows if (r.get("org") or r.get("url")) and off_limits(r) is None
            and (_status(r) == TO_RESEARCH.lower()
                 or (_status(r) == NEEDS_VIDEO.lower() and (r.get("video") or "").strip()))]


CONTACT_STATUSES = {DRAFTED.lower(), NEEDS_VIDEO.lower(), "needs_human"}


def contact_rows(rows: list[dict], events: list[dict]) -> list[dict]:
    """Rows with a draft but no email, never searched before (a contact event in the
    Events tab means a search ran; retries are `run.py --find-contacts`, by hand)."""
    searched = {row_key(e) for e in events
                if e.get("event") in ("contact_found", "contact_not_found")}
    return [r for r in rows if _status(r) in CONTACT_STATUSES
            and not (r.get("email") or "").strip() and (r.get("url") or "").strip()
            and (r.get("track") or "").strip() in CHECKER_TRACKS
            and row_key(r) not in searched and off_limits(r) is None]


def run_daily(tracker: Tracker, gmail: GmailDrafts, *, contacts: ContactStep | None = None,
              org_step=None, job_step=None,
              process_fn: Callable = process, cfg: DailyConfig | None = None,
              follow_cfg=None, today: date | None = None, runlog: RunLog | None = None,
              log: Callable[[str], None] = print) -> DailyResult:
    from osivex import output
    from osivex.followups import Config, FollowUpStep

    cfg = cfg or DailyConfig()
    today = today or et_date()
    rl = runlog or RunLog(mode="full")
    res = DailyResult()

    # 1. sync -------------------------------------------------------------------------
    res.steps.append("sync")
    log(f"\n==== Daily run {today.isoformat()} (New York) ====")
    if not tracker.available:
        raise DailyError(f"the tracker is required for --daily: "
                         f"{getattr(tracker.store, 'reason', '') or tracker.failed}")
    rows = tracker.all_rows()
    if tracker.failed:
        raise DailyError(f"the tracker could not be read: {tracker.failed}")
    gmail.use_tracker(tracker, today)
    if gmail.client() is None:
        raise DailyError(f"Gmail is required for --daily: {gmail.disabled}")
    tests = sum(1 for r in rows if off_limits(r))
    res.lines.append(f"Tracker: {len(rows)} row(s); {len(gmail.blocked)} Do not contact "
                     f"address(es); {tests} test / demo row(s) left alone; Gmail drafts already made today: {gmail.used_today} "
                     f"of {gmail.limit}")

    # 2. follow-ups -------------------------------------------------------------------
    res.steps.append("follow-ups")
    log("\n---- Follow-ups ----")
    fstep = FollowUpStep(tracker, gmail, follow_cfg or Config.from_env(log=log), today,
                         log=log)
    fstep.run()
    res.lines.append(fstep.describe())
    _flush(tracker, res)

    # 3. contacts for rows that already have a draft -----------------------------------
    res.steps.append("contacts")
    log("\n---- Contacts ----")
    todo = contact_rows(rows, tracker.all_events())
    if contacts is None:
        res.lines.append(f"Contacts: off ({len(todo)} row(s) waiting)")
    else:
        found = searched = 0
        for row in todo[:cfg.max_contacts]:
            try:
                t = target_from_row(row)
            except ValueError as e:
                log(f"  {row.get('org')}: invalid row: {e}")
                continue
            org = t.org or t.name
            log(f"=== {org} ===")
            try:
                r, why = contacts.apply(t, output.target_dir(t.name), rl, retry_not_found=True)
            except FatalAPIError as e:
                res.errors.append(f"contact search stopped: {e}")
                break
            except Exception as e:  # noqa: BLE001 - one site must not stop the run
                log(f"  contact search failed: {str(e)[:200]}")
                continue
            if r is None:
                continue
            searched += 1
            found += int(r.found)
            out_row, event = contact_outcome(org, t.url or "", r, current=row, find_only=True,
                                             timestamp=rl.last.get("timestamp"))
            if r.found and (row.get("gmail_draft_id") or "").strip():
                base = out_row.get("reason", row.get("reason") or "")
                note = f"email found after the Gmail draft: add {r.email} as To"
                out_row.update(status=row.get("status") or DRAFTED,
                               reason=f"{base}; {note}" if base else note)
            tracker.record(out_row, event)
        left = max(0, len(todo) - cfg.max_contacts)
        res.lines.append(f"Contacts: {searched} searched, {found} found"
                         + (f"; {left} wait for the next run" if left else ""))
        _flush(tracker, res)

    # 3b. new organizations from public sources ---------------------------------------
    res.steps.append("orgs")
    log("\n---- New organizations ----")
    added_rows: list[dict] = []
    late_errors: list[str] = []
    if org_step is None:
        res.lines.append("Org finder: off")
    else:
        try:
            added_rows = org_step.run(rows)
            res.lines.append(org_step.describe())
        except FatalAPIError:
            raise
        except Exception as e:  # noqa: BLE001 - the targets step still runs
            msg = f"org finder failed: {str(e).splitlines()[0][:200] if str(e) else type(e).__name__}"
            log(f"  {msg}")
            res.lines.append(f"Org finder: failed ({msg})")
            late_errors.append(msg)
        _flush(tracker, res)

    # 3c. jobs and Hire-1099 leads ------------------------------------------------------
    res.steps.append("jobs")
    log("\n---- Jobs ----")
    if job_step is None:
        res.lines.append("Job finder: off")
    else:
        try:
            added_rows += job_step.run(rows + added_rows)
            res.lines.append(job_step.describe())
            late_errors += [f"job finder: {e}" for e in job_step.errors]
        except FatalAPIError:
            raise
        except Exception as e:  # noqa: BLE001 - the targets step still runs
            msg = f"job finder failed: {str(e).splitlines()[0][:200] if str(e) else type(e).__name__}"
            log(f"  {msg}")
            res.lines.append(f"Job finder: failed ({msg})")
            late_errors.append(msg)
        if today.weekday() == 0:
            try:
                line = job_step.manual_line()
            except Exception:  # noqa: BLE001 - a reminder only
                line = ""
            if line:
                res.lines.append(line)
        _flush(tracker, res)

    # 4. new targets from the sheet ---------------------------------------------------
    res.steps.append("targets")
    log("\n---- New targets ----")
    candidates = new_target_rows(rows + added_rows)
    done = 0
    stopped = ""
    for row in candidates:
        if res.errors:
            stopped = "stopped after an error"
            break
        if done >= cfg.max_targets:
            stopped = f"{TARGETS_ENV}={cfg.max_targets} reached"
            break
        if gmail.remaining() <= 0:
            stopped = "today's Gmail limit is used up"
            break
        name = (row.get("org") or row.get("url") or "").strip()
        log(f"\n=== {name} ===")
        url = (row.get("url") or "").strip()
        try:
            t = target_from_row(row)
        except ValueError as e:
            log(f"  Invalid row: {e}")
            tracker.record_outcome(name, url, {"status": "failed",
                                               "reason": f"invalid row: {e}"}, mode=rl.mode)
            done += 1
            continue
        if t.recipient and t.recipient.lower() in gmail.blocked:
            reason = f"{t.recipient} is on the Do not contact list"
            log(f"  Skipped: {reason}")
            rec = rl.step(t.name, url, "target", "skipped", reason)
            tracker.record_outcome(t.org or t.name, url, {"status": "skipped", "reason": reason,
                                                          "timestamp": rec["timestamp"]},
                                   mode=rl.mode, track=t.track)
            done += 1
            continue
        try:
            s = process_fn(t, max_pages=cfg.max_pages, check_only=False, runlog=rl,
                           contacts=contacts)
        except FatalAPIError as e:
            res.errors.append(f"stopped: {e}")
            s = {"org": t.name, "url": url, "status": "needs_draft", "reason": str(e),
                 "timestamp": rl.last.get("timestamp", "")}
        except Exception as e:  # noqa: BLE001 - one bad target must not stop the run
            log(f"  Error: {e}")
            rec = rl.step(t.name, url, "target", "failed", str(e)[:300])
            s = {"org": t.name, "url": url, "status": "failed", "reason": str(e)[:120],
                 "timestamp": rec["timestamp"]}
        res.targets.append(s)
        record_result(tracker, t, url, s, rl.mode, gmail)
        done += 1
    _flush(tracker, res)
    by: dict[str, int] = {}
    for s in res.targets:
        by[s.get("status", "?")] = by.get(s.get("status", "?"), 0) + 1
    waiting = len(candidates) - done
    res.lines.append(
        f"New targets: {done} processed"
        + (f" ({', '.join(f'{k} {v}' for k, v in sorted(by.items()))})" if by else "")
        + (f"; {waiting} still waiting ({stopped})" if waiting and stopped else ""))

    # 5. summary ----------------------------------------------------------------------
    res.steps.append("summary")
    gm = gmail.describe()
    if gm:
        res.lines.append(gm)
    res.lines.append(f"Gmail: {gmail.used_today + gmail.created} new draft(s) today of "
                     f"{gmail.limit}")
    if gmail.disabled:
        res.errors.append(f"Gmail: {gmail.disabled}")
    res.errors += late_errors
    res.lines.append("Errors: " + ("; ".join(res.errors) if res.errors else "none"))
    log("\n==== Daily summary ====")
    for line in res.lines:
        log(line)
    return res


def _flush(tracker: Tracker, res: DailyResult) -> None:
    r = tracker.flush()
    if r.skipped:
        res.errors.append(f"tracker not written: {r.skipped}")
