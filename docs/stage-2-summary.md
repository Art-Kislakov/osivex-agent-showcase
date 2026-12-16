# Stage 2 — Summary (Google Sheets tracker)

Branch `stage-2-sheets-tracker`. No email was sent. The tracker never sends anything;
it records what the agent did and what Art decided.

Why this stage: results lived only in `out/` and the console. Art needs one place
that shows every target, what the agent found, what is waiting for him, and what he
already did, and he needs to be able to edit it from anywhere without the agent
undoing his edits.

## 1. What changed

| # | Task | Status | Notes |
|---|---|---|---|
| 0 | Secrets folder | Done | `secrets/` git-ignored (verified with `git check-ignore`), `.env.example` has `OSIVEX_SHEET_ID`, `OSIVEX_OAUTH_CLIENT`, `OSIVEX_OAUTH_TOKEN` (no values). |
| 1 | Google sign-in | Done | `osivex/google_auth.py`: OAuth installed-app flow (Desktop client, Internal consent screen), token cached in `secrets/token.json` with mode 0600 and refreshed automatically; scopes per service (`spreadsheets` now, `gmail.compose` in Stage 3 triggers one new consent). Never opens a browser without a terminal; never prints the client file, token or client id. Service-account keys are blocked by our Workspace policy (DECISIONS.md). |
| 2 | Storage interface | Done | `TrackerStore` with `SheetsStore`, `MemoryStore` (tests) and `NullStore` (not configured). Ownership rules in one pure function, `merge_org`. |
| 3 | Two tabs | Done | `Organizations` (16 columns, key org + url, normalized like the run log) and `Events` (append-only). Tabs and missing header columns are created by the code; columns are found by name. |
| 4 | Human-owned columns | Done | `notes` never written; `track`, `segment`, `population`, `employees`, `contact` only filled when empty; human statuses (`Ready to send`, `Sent`, `Replied`, `Follow-up`, `Closed`, anything else typed by hand) never touched; agent statuses only move forward. |
| 5 | Statuses | Done | Agent order `To research < failed < needs_manual < needs_draft < skipped < needs_human < Needs video < Drafted`. A clean draft is `Needs video` (Direct/Partner without a video) or `Drafted`. Every target from targets.csv gets a `To research` row before any work. |
| 6 | Batched writes | Done | One flush per run, also after a fatal stop: read both tabs, one batch update of changed cells, one append for new rows, one for events. Values written RAW. |
| 7 | Retries | Done | `retry.RetryPolicy`; `SHEETS` policy: 429/5xx/connection errors retried, 400/401/403/404 not. Errors never show the sheet id. |
| 8 | Missing config | Done | No `OSIVEX_SHEET_ID` → `Tracker skipped: OSIVEX_SHEET_ID not set`, run unchanged. `--no-tracker` to skip on purpose. A tracker error never stops a run. |
| 9 | `--sync-tracker` | Done | Replays `out/run-log.jsonl` + `out/<org>/` through the same rules. Running it twice writes nothing. |
| 10 | Tests | Done | 223 passed (144 before). New: `test_google_auth.py`, `test_tracker.py`, `test_sheets.py` (fake spreadsheet), `test_tracker_run.py`. No network, no Google. |
| 11 | Docs | Done | README (tracker section, setup), DECISIONS.md, LESSONS.md, BRIEF.md, CLAUDE.md layout, `docs/failure-handling.md`, `docs/backlog.md`. |
| 12 | Sheet formatting (Art's request after the manual check) | Done | Row 1 frozen on both tabs; `status` dropdown with all 13 statuses (not strict); statuses compared ignoring case; the code never deletes a tab (`Sheet1` stays). Verified on the live sheet: frozen rows 1/1, `ONE_OF_LIST` with 13 values on the status cells, tabs `Sheet1, Organizations, Events`. |

## 2. Real-data check

2026-12-08, with Art at the browser, against the real tracker sheet.

| Step | Result |
|---|---|
| `OSIVEX_SHEET_ID` format check (value never printed) | First found `https:` stuck in front of the 44-character id (copied from the address bar); removed, then valid |
| `python -m osivex.google_auth` | Browser opened, Art approved; token saved as `secrets/token.json`, mode `-rw-------`; scope `spreadsheets` only |
| `python run.py --sync-tracker` | Tabs `Organizations` and `Events` created; 7 new rows, 8 events from `out/` (3 `skipped`, 2 `needs_manual`, 1 `failed`, 1 `needs_draft`) |
| `--sync-tracker` again | `0 new, 0 changed, 0 events` |
| `run.py <W3C BAD> --org "City of CityLights" --check-only` | Verdict worth contacting; row updated in place (`needs_draft`, 3 pages checked, 0 blocked), 1 new event; 9 events total |

Found by Art afterwards: from a fresh IntelliJ terminal the tracker said
`OSIVEX_SHEET_ID not set`, because the code never read `.env` (our runs had sourced it).
Fixed with `osivex/env.py`; verified with an empty environment and another working
directory (`0 new, 0 changed, 0 events`). See LESSONS.md.

Art's manual check from his IntelliJ terminal: the tracker connects, and a status and
`notes` set by hand were kept after a re-run.

## 3. Not in this stage

See `docs/backlog.md`: `--from-sheet`, the contact source URL and axe-vs-ANDI columns,
personal Gmail for Hire-W2 (Stage 3), the first sign-in on GitHub Actions (Stage 5).
