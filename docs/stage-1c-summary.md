# Stage 1c — Summary (reliability and failure handling)

Branch `stage-1c-failure-handling`. No email was sent and no API call was made during
the real-data check (`--check-only`).

Why this stage: the first real batch (5 Florida city websites, 2026-12-07) produced
five SKIPs that all looked normal. Two of them were wrong: one city's homepage was an
"Access Denied" page and another's key pages were Cloudflare challenges, and axe
scanned those pages as if they were the real sites.

## 1. What changed

| # | Task | Status | Notes |
|---|---|---|---|
| 1 | Numeric population / employees (backlog 1) | Done | `80380` → `50k+`, `7` → `under-15`, conversion logged. Other values warn, are treated as unknown, and get a VERIFY item. Previously the whole row was rejected. |
| 2 | Blocked sites → `needs_manual` + `out/manual-queue.csv` (backlog 2) | Done | `osivex/blocks.py` checks status, title and challenge markers on every page. Blocked homepage: no scan. Blocked key page: recorded, discovery stops; a SKIP becomes `needs_manual`. Queue: `org, url, reason, date`, once per target per day. Honest User-Agent; no bypassing of any kind. |
| 3 | Duplicate key pages by final URL (backlog 3) | Done | Compared after navigation; the next candidate is taken. |
| 4 | Timeouts | Done | Page load 45 s, axe 60 s (`Promise.race`), both overridable by env. A failed key page is recorded and replaced; attempts are capped. |
| 5 | Claude API retries | Done | `osivex/retry.py`: 429/5xx/529/timeouts retried 3 times (2-4-8 s, `retry-after` up to 30 s). 400/401/403/404 never retried: `FatalAPIError` stops the batch with a hint. SDK retries off. |
| 6 | Target statuses | Done | `ok, skipped, needs_manual, needs_draft, needs_human, failed`, one next action each. |
| 7 | `out/run-log.jsonl` + summary table | Done | One line per target per step with duration and timestamp. Summary: org, pages, status, draft, reason. |
| 8 | `--resume` | Done | Skips `ok` / `skipped`; a check-only `ok` is not done for a full run. |
| 9 | Tests | Done | 144 passed (93 before). New: `test_blocks.py`, `test_crawl.py`, `test_retry.py`, `test_statuses.py`, resume and 401 tests in `test_batch.py`, `conftest.py` keeps tests out of the real `out/`. |
| 10 | Docs | Done | `docs/failure-handling.md` (failure modes, statuses, tuning, planned Stage 4 agent limits), DECISIONS.md, LESSONS.md, README.md, BRIEF.md, CLAUDE.md layout. |

The page loop in the checker is now a pure `crawl()` with an injected loader, so
blocked, failed and duplicate pages are tested without a browser.

## 2. Real-data check

Same 5 cities, `python run.py --targets targets.csv --check-only`:

| Target | Before (Stage 1b) | Now |
|---|---|---|
| City A | SKIP, "no high-impact issues" (scanned the Access Denied page) | `needs_manual`, homepage blocked, in the manual queue |
| City B | SKIP, homepage only (key pages were Cloudflare challenges) | `needs_manual`, homepage blocked (Cloudflare), in the manual queue |
| City C | SKIP, staff directory scanned twice | SKIP, duplicate recorded, a Forms page checked instead |
| City D | SKIP, contrast only | SKIP, contrast only (unchanged) |
| City E | SKIP, contrast only | SKIP, contrast only (unchanged) |

W3C BAD (`targets.example.csv`, check-only): unchanged, worth contacting, 3 pages;
`--resume` then skipped it and re-reported only the broken example row.

Real names and results stay in `out/` (git-ignored).

## 3. To check or decide

- [ ] **Manual ANDI review** of the 2 sites in `out/manual-queue.csv` (Art).
- [ ] **Threshold:** one of the SKIP cities had list-structure errors (`<dl>`/`<dt>`,
  WCAG 1.3.1) that a screen reader does announce, but they are not in the heard
  rules. Decide after more batches whether structure rules should count.
- [ ] **Still no real draft:** 0 of 5 targets produced a draft. The next batch may
  need different targets (smaller towns, school districts, clinics).
- [ ] **Stage 4 agent limits** in `docs/failure-handling.md` are proposals; confirm
  before Stage 4.
- [ ] Carried over: the postal address in the signature, before the first real send.
