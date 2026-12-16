"""OSIVEX helper — Checker + Writer.

Usage:
  python run.py https://www.example-city.gov --org "City of Example" \\
      --track Direct --segment City --population 50k+
  python run.py https://clinic.com --org "Sunrise Clinic" --track Direct --segment Clinic \\
      --employees 15+ --contact Maria
  python run.py https://studio.com --org "Pixel Studio" --track Partner --segment "Web agency" \\
      --built-for "City of Example"   # url = a site the studio built
  python run.py --org "Acme 508 Services" --track Hire-1099 --segment "508 contractor"
  python run.py https://site.gov --check-only --max-pages 1
  python run.py --targets targets.csv [--check-only] [--max-pages 3] [--resume]
  python run.py --sync-tracker      # rebuild the Google Sheet tracker from out/
  python run.py --gmail-pending     # Gmail drafts owed from earlier runs (limit, failure)
  python run.py --targets targets.csv --find-contacts   # only look for missing contacts
  python run.py --follow-ups        # sent_at, due follow-ups, Closed (sheet + Gmail)
  python run.py --daily             # the scheduled run (GitHub Actions): sync, follow-ups,
                                    # contacts, new orgs, To research rows from the sheet
  python run.py --find-orgs [--dry-run] [--limit 10] [--region south-fl]
                                    # new Florida orgs from public sources -> To research
  python run.py --refresh-sources   # re-download the Florida source data into data/fl/
  python run.py --find-jobs [--dry-run] [--limit 15]
                                    # relevant jobs -> the Jobs tab; subcontractors ->
                                    # Hire-1099 To research rows (config/*.toml)

Checks the homepage plus up to 2 key pages, applies the "worth contacting"
threshold (osivex/threshold.py) and writes out/<org-slug>/findings.json,
verify.csv and draft.txt. Every step goes to out/run-log.jsonl; blocked sites go to
out/manual-queue.csv. Sends nothing. Failure handling: docs/failure-handling.md.

When OSIVEX_SHEET_ID is set, every target is also recorded in the Google Sheet
tracker (osivex/tracker.py), written once at the end of the run. Without it, or
with --no-tracker, the tracker is skipped with one line in the console.

Every `Drafted` target (Direct / Partner with a video, Hire-1099) also gets a draft in
Gmail Drafts of info@osivex.com (osivex/gmail_drafts.py), at most
OSIVEX_GMAIL_DAILY_LIMIT new ones per run. Never sent: Art sends by hand. An existing
Gmail draft is kept unless --regen. --no-gmail skips the step.

A target worth contacting with no email gets a contact search on its own site first
(osivex/finder.py, a bounded agent; osivex/contact_step.py). An address is used only
if it is on a page the finder fetched, with that page as email_source. --no-contacts
skips the search; --find-contacts runs only the search (no check, no draft, no Gmail)
for targets with an empty email, retrying earlier misses.

Follow-ups (osivex/followups.py) and the unattended daily run (osivex/daily.py) work
from the tracker sheet alone; a failed --daily exits with code 1 (the GitHub Actions
job fails and GitHub emails Art).
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from osivex.env import load_env
from osivex.output import OUT
from osivex.pipeline import (EMPLOYEES, POPULATIONS, SEGMENTS, TRACKS, Target, process,
                             read_targets, target_from_row)
from osivex.retry import FatalAPIError
from osivex.runlog import MANUAL_QUEUE, RunLog, is_done, last_final_statuses, target_key
from osivex.contact_step import ContactStep, contact_outcome
from osivex.daily import record_result as _record
from osivex.gmail_drafts import GmailDrafts, open_gmail
from osivex.tracker import NullStore, Tracker, open_tracker


def run_batch(path: Path, max_pages: int, check_only: bool, process_fn=process,
              resume: bool = False, runlog: RunLog | None = None,
              tracker: Tracker | None = None,
              gmail: GmailDrafts | None = None,
              contacts: ContactStep | None = None) -> list[dict]:
    """Process every row of targets.csv.

    A bad row or a crashed target is recorded and the batch goes on. A FatalAPIError
    (invalid key, invalid request) stops the batch: every other target would fail the
    same way. With `resume`, targets whose last status is ok or skipped are not run.
    The tracker is written once at the end, also when the batch stops early.
    """
    rl = runlog or RunLog(mode="check-only" if check_only else "full")
    tracker = tracker or Tracker(NullStore("not configured"))
    done = last_final_statuses(rl.path) if resume else {}
    rows = read_targets(path)
    for _, row in rows:  # every target gets a row (To research) before any work
        try:
            tracker.record_target(target_from_row(row))
        except ValueError:
            pass  # reported in the loop below
    summaries: list[dict] = []
    try:
        _run_rows(rows, max_pages, check_only, process_fn, resume, rl, tracker, done,
                  summaries, gmail, contacts)
    finally:
        print_summary(summaries)
        if contacts is not None:
            print(contacts.describe())
        _gmail_summary(gmail)
        tracker.flush()
    return summaries


def _run_rows(rows, max_pages, check_only, process_fn, resume, rl, tracker, done,
              summaries, gmail=None, contacts=None) -> None:
    extra = {"contacts": contacts} if contacts is not None else {}
    for line, row in rows:
        name = (row.get("org") or row.get("url") or f"line {line}").strip()
        url = (row.get("url") or "").strip()
        prev = done.get(target_key(row.get("org", "").strip(), url))
        if resume and is_done(prev, rl.mode):
            print(f"\n=== {name} (line {line}) === already {prev['status']}, skipped (--resume)")
            continue
        print(f"\n=== {name} (line {line}) ===")
        try:
            t = target_from_row(row)
        except ValueError as e:
            print(f"  Invalid row: {e}")
            rl.step(name, url, "validate", "failed", str(e))
            rec = rl.step(name, url, "target", "failed", f"invalid row: {e}")
            s = _row(name, url, "failed", f"invalid row: {e}", rec["timestamp"])
            summaries.append(s)
            tracker.record_outcome(name, url, s, mode=rl.mode)
            continue
        try:
            s = process_fn(t, max_pages=max_pages, check_only=check_only, runlog=rl, **extra)
        except FatalAPIError as e:
            s = _row(t.name, url, "needs_draft", str(e), rl.last.get("timestamp", ""))
            summaries.append(s)
            _record(tracker, t, url, s, rl.mode, gmail)
            print(f"\nSTOPPED: {e}\nFix it, then run again with --resume: targets "
                  f"already ok or skipped will not be repeated.")
            break
        except Exception as e:  # noqa: BLE001 - one bad target must not stop the batch
            print(f"  Error: {e}")
            rec = rl.step(t.name, url, "target", "failed", str(e)[:300])
            s = _row(t.name, url, "failed", str(e)[:120], rec["timestamp"])
        summaries.append(s)
        _record(tracker, t, url, s, rl.mode, gmail)


def _gmail_summary(gmail: GmailDrafts | None) -> None:
    line = gmail.describe() if gmail is not None else ""
    if line:
        print(line)


def _row(org: str, url: str, status: str, reason: str, timestamp: str = "") -> dict:
    return {"org": org, "url": url, "status": status, "reason": reason, "pages": "-",
            "draft": False, "timestamp": timestamp}


def find_contacts(targets: list[tuple[str, dict | Target]], contacts: ContactStep,
                  tracker: Tracker, runlog: RunLog | None = None,
                  refind: bool = False) -> list[dict]:
    """--find-contacts: only the contact search, for targets with an empty email.
    No check, no draft, no Gmail. Sites whose last run was needs_manual (blocked)
    are skipped. Returns one row per target for the summary table."""
    from osivex import output
    rl = runlog or RunLog(mode="find-contacts")
    last = last_final_statuses(rl.path)
    rows: list[dict] = []
    try:
        for label, src in targets:
            try:
                t = src if isinstance(src, Target) else target_from_row(src)
            except ValueError as e:
                rows.append({"org": label, "result": "invalid row", "detail": str(e)})
                continue
            org = t.org or t.name
            print(f"\n=== {org} ===")
            cur = tracker.current(org, t.url)
            prev = last.get(target_key(org, t.url or ""))
            if (prev or {}).get("status") == "needs_manual" or \
                    (cur or {}).get("status", "").strip() == "needs_manual":
                contacts.skipped["needs_manual site"] = \
                    contacts.skipped.get("needs_manual site", 0) + 1
                print("  Skipped: needs_manual site (blocked); review it by hand")
                rows.append({"org": org, "result": "skipped", "detail": "needs_manual site"})
                continue
            from osivex.contact_step import read_saved
            d = output.target_dir(t.name)
            before = read_saved(d)
            res, why = contacts.apply(t, d, rl, retry_not_found=True, refind=refind)
            if res is None:
                print(f"  Skipped: {why}")
                rows.append({"org": org, "result": "skipped", "detail": why})
                continue
            tracker.record(*contact_outcome(org, t.url or "", res, current=cur,
                                            find_only=True, timestamp=rl.last.get("timestamp"),
                                            previous=before if refind else None))
            rows.append({"org": org, "result": "found" if res.found else "not found",
                         "role": res.role_label if res.found else "",
                         "email": res.email or "", "source": res.email_source or "",
                         "name": res.contact or "", "detail": "; ".join(res.notes)
                         if res.found else res.reason})
    finally:
        print("\n==== Contacts ====")
        for r in rows:
            if r["result"] == "found":
                print(f"{r['org'][:32]:<32} FOUND  {r['email']}  [{r['role']}"
                      f"{', ' + r['name'] if r['name'] else ''}]\n{'':<39}source: {r['source']}"
                      + (f"\n{'':<39}note: {r['detail']}" if r["detail"] else ""))
            else:
                print(f"{r['org'][:32]:<32} {r['result']}: {r.get('detail', '')[:120]}")
        print(contacts.describe())
        tracker.flush()
    return rows


def print_summary(summaries: list[dict]) -> None:
    print("\n==== Summary ====")
    print(f"{'org':<32} {'pages':<24} {'status':<13} {'draft':<6} reason")
    for s in summaries:
        print(f"{s['org'][:32]:<32} {s.get('pages', '-')[:24]:<24} {s['status']:<13} "
              f"{'yes' if s.get('draft') else 'no':<6} {s.get('reason', '')[:110]}")
    counts: dict[str, int] = {}
    for s in summaries:
        counts[s["status"]] = counts.get(s["status"], 0) + 1
    print(", ".join(f"{k}: {v}" for k, v in sorted(counts.items())) or "no rows")
    if counts.get("needs_manual"):
        print(f"Manual ANDI review queue: {OUT / MANUAL_QUEUE}")


def _open_gmail(tracker: Tracker, **kw) -> GmailDrafts:
    """The Gmail step, with today's draft count and the Do not contact list read from
    the tracker (the daily limit is per day, not per run)."""
    gmail = open_gmail(**kw)
    if not gmail.disabled:
        gmail.use_tracker(tracker)
    return gmail


def fail(message: str) -> int:
    """Print an error (a GitHub Actions error annotation in CI) and return exit code 1."""
    prefix = "::error::" if os.environ.get("GITHUB_ACTIONS") else "ERROR: "
    print(f"{prefix}{' '.join(message.split())}")
    return 1


def daily(no_contacts: bool = False) -> int:
    """`--daily`: the scheduled run. Returns the exit code."""
    from osivex.daily import DailyError, run_daily
    tracker = open_tracker()
    gmail = open_gmail()
    contacts = None
    if not no_contacts:
        from osivex.finder import Finder
        contacts = ContactStep(Finder(), tracker)
    from osivex.jobs import JobStep
    from osivex.org_finder import OrgStep
    try:
        res = run_daily(tracker, gmail, contacts=contacts, org_step=OrgStep(tracker),
                        job_step=JobStep(tracker))
    except DailyError as e:
        return fail(f"Daily run failed: {e}")
    except FatalAPIError as e:
        tracker.flush()
        return fail(f"Daily run stopped: {e}")
    if res.errors:
        return fail("Daily run finished with errors: " + "; ".join(res.errors))
    return 0


def find_orgs(dry_run: bool, limit: int | None, region: str | None) -> int:
    """`--find-orgs`: new organizations into the tracker (To research / needs_manual).
    The tracker is required (dedup reads every row); a dry run opens it read-only and
    writes nothing to it, only out/org-finder.csv."""
    from osivex.org_finder import OrgFinderConfig, OrgStep
    tracker = open_tracker(read_only=dry_run)
    if not tracker.available:
        return fail("--find-orgs needs the tracker (OSIVEX_SHEET_ID): it checks every row "
                    "so no organization is added twice")
    rows = tracker.all_rows()
    if tracker.failed:
        return fail(f"the tracker could not be read: {tracker.failed}")
    cfg = OrgFinderConfig.from_env()
    if limit is not None:
        cfg.daily = limit
    if region:
        cfg.region = region
    step = OrgStep(tracker, cfg, dry_run=dry_run)
    step.run(rows)
    print("\n" + step.describe())
    print(f"Copy of the list: {OUT / 'org-finder.csv'}")
    if dry_run:
        return 0
    tracker.flush()
    return 1 if tracker.failed else 0


def find_jobs(dry_run: bool, limit: int | None) -> int:
    """`--find-jobs`: relevant jobs into the Jobs tab, subcontractors into Organizations
    (Hire-1099, To research). The tracker is required (dedup reads every row); a dry run
    opens it read-only and writes nothing to it, only out/jobs.csv."""
    from osivex.jobs import JobsConfig, JobStep
    tracker = open_tracker(read_only=dry_run)
    if not tracker.available:
        return fail("--find-jobs needs the tracker (OSIVEX_SHEET_ID): it checks every Jobs "
                    "row so no job is added twice")
    rows = tracker.all_rows()
    if tracker.failed:
        return fail(f"the tracker could not be read: {tracker.failed}")
    cfg = JobsConfig.from_env()
    if limit is not None:
        cfg.daily = limit
    step = JobStep(tracker, cfg, dry_run=dry_run)
    try:
        step.run(rows)
    except FatalAPIError:
        raise
    except Exception as e:  # noqa: BLE001 - one clear line
        return fail(f"job finder failed: {str(e)[:300]}")
    print("\n" + step.describe())
    line = step.manual_line()
    if line:
        print(line)
    print(f"Copy of the list: {OUT / 'jobs.csv'}")
    if step.errors:
        return fail("; ".join(step.errors))
    if dry_run:
        return 0
    tracker.flush()
    return 1 if tracker.failed else 0


def refresh_sources() -> int:
    """`--refresh-sources`: download every source and rewrite data/fl/."""
    from datetime import date

    from osivex import org_sources as src
    try:
        counts = src.refresh(src.http_get, today=date.today().isoformat())
    except Exception as e:  # noqa: BLE001 - one clear line; data/fl/ is left as it was
        return fail(f"refresh failed, data/fl/ unchanged: {str(e)[:300]}")
    print("data/fl/ refreshed: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
    print("Review the diff (git diff --stat data/fl) and commit it.")
    return 0


def follow_ups() -> int:
    """`--follow-ups`: only the follow-up step (sent_at, due follow-ups, Closed)."""
    from osivex.followups import Config, FollowUpStep
    tracker = open_tracker()
    if not tracker.available:
        return fail("--follow-ups needs the tracker (OSIVEX_SHEET_ID)")
    tracker.all_rows()
    if tracker.failed:
        return fail(f"the tracker could not be read: {tracker.failed}")
    gmail = _open_gmail(tracker)
    step = FollowUpStep(tracker, gmail, Config.from_env())
    step.run()
    print(step.describe())
    tracker.flush()
    return 1 if tracker.failed else 0


def _contact_step(a, tracker: Tracker) -> ContactStep | None:
    """The contact search for a normal run; none with --check-only or --no-contacts."""
    if a.check_only or a.no_contacts:
        return None
    from osivex.finder import Finder
    return ContactStep(Finder(), tracker)


def main() -> None:
    load_env()  # project .env, whatever the terminal; already-set variables win
    ap = argparse.ArgumentParser()
    ap.add_argument("url", nargs="?", help="Site to check (Direct, Partner)")
    ap.add_argument("--targets", type=Path,
                    help="Batch mode: CSV with org,url,track,segment,population,employees,contact")
    ap.add_argument("--org", default="")
    ap.add_argument("--track", choices=TRACKS, default="Direct")
    ap.add_argument("--segment", choices=SEGMENTS, default="City")
    ap.add_argument("--population",
                    help=f"City/County/School district: a number or {'/'.join(POPULATIONS)}; "
                         "picks the ADA Title II compliance date")
    ap.add_argument("--employees",
                    help=f"Clinic: a number or {'/'.join(EMPLOYEES)}; "
                         "picks the HHS Section 504 compliance date")
    ap.add_argument("--built-for", help="Partner: the client whose site the agency built")
    ap.add_argument("--contact", help="First name, only if published by the org")
    ap.add_argument("--email", help="Recipient address, only as published by the org "
                                    "(needs --email-source)")
    ap.add_argument("--email-source", help="URL of the page where the org published --email")
    ap.add_argument("--video", help="Drive/Loom link to the screen reader clip")
    ap.add_argument("--max-pages", type=int, default=3,
                    help="Pages to check including the homepage (default 3)")
    ap.add_argument("--check-only", action="store_true")
    ap.add_argument("--no-tracker", action="store_true",
                    help="Do not write to the Google Sheet tracker this run")
    ap.add_argument("--sync-tracker", action="store_true",
                    help="Rebuild the Google Sheet tracker from out/run-log.jsonl and "
                         "out/<org>/ (safe to repeat), then exit")
    ap.add_argument("--no-gmail", action="store_true",
                    help="Do not create Gmail drafts this run")
    ap.add_argument("--regen", action="store_true",
                    help="Replace an existing Gmail draft with the new text (your edits "
                         "in Gmail are lost). Default: an existing Gmail draft is kept")
    ap.add_argument("--gmail-pending", action="store_true",
                    help="Create the Gmail drafts still owed from earlier runs (limit "
                         "reached, Gmail failed), from out/, then exit")
    ap.add_argument("--find-contacts", action="store_true",
                    help="Only look for missing contacts (targets with an empty email) on "
                         "their own sites; no check, no draft, no Gmail")
    ap.add_argument("--refind", action="store_true",
                    help="With --find-contacts: search again also where the finder found "
                         "a contact before (never where you typed the email)")
    ap.add_argument("--no-contacts", action="store_true",
                    help="Do not look for missing contacts this run")
    ap.add_argument("--daily", action="store_true",
                    help="The scheduled run: sync, follow-ups, contacts, new organizations "
                         "(org finder), then rows with status To research from the tracker "
                         "sheet (not targets.csv)")
    ap.add_argument("--follow-ups", action="store_true",
                    help="Only follow-ups: record sent_at, draft due follow-ups in Gmail, "
                         "close rows with no reply")
    ap.add_argument("--find-orgs", action="store_true",
                    help="Add new Florida organizations from public sources to the tracker "
                         "(To research once the website is verified, else needs_manual)")
    ap.add_argument("--find-jobs", action="store_true",
                    help="Add relevant jobs (USAJOBS, public company boards) to the Jobs tab "
                         "and subcontractor companies as Hire-1099 To research rows")
    ap.add_argument("--dry-run", action="store_true",
                    help="With --find-orgs or --find-jobs: show what would be added; the "
                         "tracker is only read")
    ap.add_argument("--limit", type=int,
                    help="With --find-orgs: new organizations this run (default "
                         "OSIVEX_ORG_FINDER_DAILY or 10); with --find-jobs: new jobs "
                         "(default OSIVEX_JOBS_DAILY or 15)")
    ap.add_argument("--region", choices=("south-fl", "south-fl-only", "statewide"),
                    help="With --find-orgs: south-fl = Palm Beach, Broward, Miami-Dade "
                         "first, then statewide (default)")
    ap.add_argument("--refresh-sources", action="store_true",
                    help="Download the Florida source data again into data/fl/, then exit")
    ap.add_argument("--resume", action="store_true",
                    help="Batch: skip targets whose last status in out/run-log.jsonl is "
                         "ok or skipped")
    a = ap.parse_args()

    if a.max_pages < 1:
        ap.error("--max-pages must be at least 1")
    org_opts = a.dry_run or a.limit is not None or a.region
    if a.find_jobs:
        others = [a.url, a.targets, a.check_only, a.no_tracker, a.sync_tracker, a.no_gmail,
                  a.regen, a.gmail_pending, a.find_contacts, a.refind, a.resume, a.daily,
                  a.follow_ups, a.no_contacts, a.find_orgs, a.refresh_sources, a.region]
        if any(others):
            ap.error("--find-jobs (with --dry-run, --limit) runs on its own")
        if a.limit is not None and a.limit < 0:
            ap.error("--limit must be 0 or more")
        sys.exit(find_jobs(a.dry_run, a.limit))
    if a.find_orgs or a.refresh_sources:
        others = [a.url, a.targets, a.check_only, a.no_tracker, a.sync_tracker, a.no_gmail,
                  a.regen, a.gmail_pending, a.find_contacts, a.refind, a.resume, a.daily,
                  a.follow_ups, a.no_contacts, a.find_orgs and a.refresh_sources,
                  a.refresh_sources and org_opts]
        if any(others):
            ap.error("--find-orgs (with --dry-run, --limit, --region) and --refresh-sources "
                     "run on their own")
        if a.limit is not None and a.limit < 0:
            ap.error("--limit must be 0 or more")
        sys.exit(refresh_sources() if a.refresh_sources else
                 find_orgs(a.dry_run, a.limit, a.region))
    if org_opts:
        ap.error("--dry-run and --limit work with --find-orgs or --find-jobs; --region "
                 "with --find-orgs only")
    if a.daily or a.follow_ups:
        others = [a.url, a.targets, a.check_only, a.no_tracker, a.sync_tracker, a.no_gmail,
                  a.regen, a.gmail_pending, a.find_contacts, a.refind, a.resume,
                  a.daily and a.follow_ups, a.follow_ups and a.no_contacts]
        if any(others):
            ap.error("--daily and --follow-ups run on their own (--daily takes "
                     "--no-contacts)")
        sys.exit(daily(a.no_contacts) if a.daily else follow_ups())
    if a.sync_tracker:
        if a.url or a.targets or a.no_tracker or a.gmail_pending:
            ap.error("--sync-tracker runs on its own")
        from osivex.tracker_sync import sync
        sync(open_tracker())
        return
    if a.gmail_pending:
        if a.url or a.targets or a.no_tracker or a.no_gmail or a.check_only or a.regen:
            ap.error("--gmail-pending runs on its own (it needs the tracker and Gmail)")
        from osivex.gmail_drafts import pending
        tracker = open_tracker()
        pending(tracker, _open_gmail(tracker))
        return
    if a.find_contacts:
        if a.no_contacts or a.check_only or a.regen or a.resume:
            ap.error("--find-contacts runs on its own (no --check-only, --regen, --resume, "
                     "--no-contacts)")
        from osivex.finder import Finder
        tracker = open_tracker(enabled=not a.no_tracker)
        step = ContactStep(Finder(), tracker)
        if a.targets:
            if a.url:
                ap.error("give either a url or --targets, not both")
            from osivex.pipeline import read_targets
            targets = [((r.get("org") or r.get("url") or f"line {n}").strip(), r)
                       for n, r in read_targets(a.targets)]
        elif a.url:
            targets = [(a.org or a.url, Target(
                org=a.org, url=a.url, track=a.track, segment=a.segment, contact=a.contact,
                email=a.email, email_source=a.email_source))]
        else:
            ap.error("--find-contacts needs a url or --targets")
        try:
            find_contacts(targets, step, tracker, refind=a.refind)
        except FatalAPIError as e:
            sys.exit(f"STOPPED: {e}")
        return
    if a.refind:
        ap.error("--refind works with --find-contacts only")
    if a.regen and (a.no_gmail or a.check_only):
        ap.error("--regen replaces Gmail drafts; it cannot go with --no-gmail or --check-only")
    if a.targets:
        if a.url:
            ap.error("give either a url or --targets, not both")
        tracker = open_tracker(enabled=not a.no_tracker)
        run_batch(a.targets, a.max_pages, a.check_only, resume=a.resume, tracker=tracker,
                  gmail=None if a.check_only else _open_gmail(
                      tracker, enabled=not a.no_gmail, regen=a.regen),
                  contacts=_contact_step(a, tracker))
        return
    if a.resume:
        ap.error("--resume works with --targets only")

    t = Target(org=a.org, url=a.url, track=a.track, segment=a.segment,
               population=a.population, employees=a.employees, contact=a.contact,
               email=a.email, email_source=a.email_source, video=a.video,
               built_for=a.built_for)
    if a.check_only and not a.url:
        ap.error("url is required for --check-only")
    try:
        t.validate()
    except ValueError as e:
        sys.exit(str(e))
    tracker = open_tracker(enabled=not a.no_tracker)
    gmail = None if a.check_only else _open_gmail(tracker, enabled=not a.no_gmail,
                                                  regen=a.regen)
    tracker.record_target(t)
    rl = RunLog(mode="check-only" if a.check_only else "full")
    contacts = _contact_step(a, tracker)
    try:
        s = process(t, max_pages=a.max_pages, check_only=a.check_only, runlog=rl,
                    contacts=contacts)
        print_summary([s])
        if contacts is not None:
            print(contacts.describe())
        _record(tracker, t, t.url or "", s, rl.mode, gmail)
        _gmail_summary(gmail)
    except FatalAPIError as e:
        _record(tracker, t, t.url or "", _row(t.name, t.url or "", "needs_draft", str(e),
                                               rl.last.get("timestamp", "")), rl.mode)
        tracker.flush()
        sys.exit(f"STOPPED: {e}")
    tracker.flush()


if __name__ == "__main__":
    main()
