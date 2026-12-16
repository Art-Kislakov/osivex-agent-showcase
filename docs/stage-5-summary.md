# Stage 5 — Summary (follow-ups, CI and a cloud schedule)

Branch `stage-5-followups-schedule`. No email was sent. Three things were added:
follow-up drafts in Gmail when a sent email gets no reply, a test run on GitHub
Actions for every push and pull request, and a daily unattended run on GitHub Actions
that works from the tracker sheet alone, so Art's Mac can be off.

Why this stage: the first emails are going out, and following up on time by hand
across dozens of organizations is easy to forget. A schedule that does not depend on
the laptop keeps the rhythm.

## 1. What changed

| # | Task | Status | Notes |
|---|---|---|---|
| 1 | `sent_at` | Done | Stamped the first time a row is seen with status Sent, once, never replaced (every track). Event `sent`. |
| 2 | Follow-up timing | Done | `OSIVEX_FOLLOWUP_DAYS` (5) business days, Mon–Fri, New York date. Pure `followups.decide()`. |
| 3 | Follow-up draft | Done | Templates, no API: 3 "checking in" + 2 "last note" per track (Direct, Partner, Hire-1099), 40–70 words, used in turn (counted from Events). Same checks as a first email; same signature; NOT READY line without the postal address. Status → Follow-up, `follow_up_count` +1, `follow_up_draft_id`, `last_follow_up_at`. Copy in `out/<org>/follow-up-N.txt` with VERIFY. |
| 4 | Was the follow-up sent? | Done | One new read-only Gmail request, `GET /drafts/{id}`: 200 = still in Drafts, wait; 404 = sent or deleted → `follow_up_sent_at`, the next step is timed from there. Deleted on purpose → Art sets Closed (README). |
| 5 | Max → Closed | Done | After `OSIVEX_FOLLOWUP_MAX` (2) follow-ups and N more business days: Closed, reason "no reply after 2 follow-up(s)", event `closed`. |
| 6 | Same thread | Done | First emails now carry our own Message-ID; thread id, Message-ID and subject go to the tracker. Follow-up: `threadId`, "Re: <subject>", In-Reply-To / References. No thread (older drafts, deleted thread) → new draft, reason "NOT in the thread", VERIFY note. |
| 7 | Art's statuses | Done | Replied, Closed, Do not contact never touched. Sent / Follow-up changed only by compare-and-set at write time (`_expect_status`): Art's edit during a run wins. |
| 8 | Do not contact | Done | New status in the dropdown. Checked by address across all rows: no first email, no follow-up, new target skipped before any work. |
| 9 | W2 / C2C | Done | No follow-ups (`sent_at` still recorded). |
| 10 | Shared daily limit | Done | `OSIVEX_GMAIL_DAILY_LIMIT` per New York day across runs, counted from Events (`drafted_gmail` "created" + `follow_up`), first emails and follow-ups together; follow-ups first. Applies to every mode, not only `--daily`. |
| 11 | CI | Done | `.github/workflows/tests.yml`: Python 3.11, `pytest` on every push and pull request, no secrets. Badge in README. Checked in a clean clone with a fresh venv (no `.env`, `secrets/`, `vendor/`): all tests pass. |
| 12 | `run.py --daily` | Done | `osivex/daily.py`: sync (sheet + Gmail required) → follow-ups → contact search for drafted rows never searched (≤ `OSIVEX_DAILY_MAX_CONTACTS`) → `To research` rows from the sheet, plus `Needs video` rows with a video link (≤ `OSIVEX_DAILY_MAX_TARGETS`, stops when the Gmail limit is used up) → summary. The sheet is flushed after every step. Exit 1 with `::error::` on any blocking problem. Also `run.py --follow-ups` for a manual run. |
| 13 | Cloud schedule | Done (not yet enabled) | `.github/workflows/daily.yml`: weekdays 13:30 UTC (8:30 EST / 9:30 EDT) + Run workflow button; `concurrency` group, no overlap; 45-minute timeout; Chromium with cache; axe-core 4.10.3 downloaded; secrets written to `secrets/` (umask 077), never echoed, removed at the end; only `out/` uploaded, 7 days. |
| 14 | Secrets | Done (Art creates them) | `ANTHROPIC_API_KEY`, `OSIVEX_SHEET_ID`, `OSIVEX_OAUTH_TOKEN_JSON` (required), `OSIVEX_OAUTH_CLIENT_JSON`, `OSIVEX_POSTAL_ADDRESS`; optional Variables for the limits. `scripts/print_github_secrets.py` prints them locally and warns about a token without Gmail scope or refresh token. Expired token → the run fails with the renewal steps in the message. |
| 15 | Minutes | Checked | ~2 min setup + ~1–1.5 min per new target → 10–15 min a run, ~22 runs a month → 250–350 min, plus ~1 min per CI run. GitHub Free: $12 of compute a month ≈ 2,000 Linux minutes at $0.006, 500 MB artifact storage. |
| 16 | Tests | Done | 530 passed (429 before). New: `test_followups.py`, `test_daily.py`, `test_workflows.py`; additions in `test_tracker.py`, `test_gmail.py`, `test_gmail_drafts.py`, `test_never_send.py` (now also scans `scripts/`), `test_tracker_run.py`. |
| 17 | Docs | Done | README (Follow-ups, Cloud schedule, secrets), DECISIONS, LESSONS, `docs/failure-handling.md`, `docs/backlog.md`, CLAUDE.md layout, `.env.example`. |

The tests Art asked for: sent_at stamping (once, every track), business-day timing
(weekends, Friday → Monday, New York date across midnight UTC), max follow-ups →
Closed, Do not contact across rows (follow-up, first email and new target), W2 / C2C
skipped, the shared daily limit (inside a run, across runs from Events, with first
emails), `--daily` step order with fakes (follow-ups before new targets), targets
read from the sheet, and no secrets in `out/`, the log or the artifact (sentinel
values, and text checks on the workflow).

## 2. New tracker columns

`gmail_thread_id`, `gmail_message_id`, `subject`, `video`, `sent_at`,
`follow_up_count`, `last_follow_up_at`, `follow_up_draft_id`, `follow_up_sent_at`. In
the existing sheet they are added at the end of the header on the next run. New
status `Do not contact` in the dropdown; new event `closed`.

For emails already drafted before this stage: `python run.py --sync-tracker` on the
Mac fills `subject` from `out/` (thread id and Message-ID only exist for drafts made
from now on, so their follow-ups will be new drafts "Re: <subject>", marked NOT in
the thread).

## 3. Real-data check: not done yet

Nothing was run against the real sheet or Gmail in this stage: the first run of the
new code adds columns to the sheet, and with rows already Sent it would stamp
`sent_at` and could draft follow-ups. That is Art's call. Proposed order:

1. On the Mac: `python run.py --sync-tracker` (back-fills subjects), then
   `python run.py --follow-ups` and look at the sheet and Gmail Drafts.
2. Create the secrets (README, Cloud schedule), push the branch, press Run workflow
   once, read the log and the artifact.
3. Merge; the schedule starts on the next weekday.
4. Check the first real follow-up's threading in Gmail (backlog).

## 4. Known limits (backlog)

US federal holidays are not skipped; the Gmail limit is not raised by date
automatically; findings for `Needs video` rows live only in the 7-day artifact; a
contact miss is not retried in the cloud; a Gmail failure mid-run leaves a `Drafted`
row without a Gmail draft until a run on the Mac.
