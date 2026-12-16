# Failure handling

How OSIVEX Agent behaves when something goes wrong: what fails, how we notice, what
the system does, and what Art sees. Added in Stage 1c after the first real batch
showed that a blocked site could be silently scanned as if it were the real one.

Guiding rules:

- **Never guess and never hide a failure.** A result we cannot trust is a
  `needs_manual` or a `failed`, never a quiet `skipped`.
- **One bad target never stops the batch.** The only exception is a permanent API
  error (bad key, invalid request): every other target would fail the same way.
- **Never get around bot protection.** No stealth plugins, captcha solving, proxies
  or evasive retries. The browser identifies itself honestly
  (`… OSIVEX-a11y-check (+https://osivex.com/audits)`). A blocked site is a
  manual-review site.
- **Keep what we already have.** Findings are saved before the Writer runs, so a
  Writer failure never loses the check.

## Target statuses

| Status | Meaning | What Art does |
|---|---|---|
| `ok` | Draft written and all code checks passed (or, with `--check-only`, worth contacting) | Verify findings in ANDI, then send by hand |
| `skipped` | Checked; below the "worth contacting" threshold | Nothing |
| `needs_manual` | Site blocks automated access; the automated result cannot be trusted | Review the site in ANDI (`out/manual-queue.csv`) |
| `needs_draft` | Check done, findings saved, but the Writer failed | Re-run with `--resume` later |
| `needs_human` | Draft written but failed a rule check (banned word, link count, price...) | Fix the draft by hand (problems are at the top of the VERIFY list) |
| `failed` | Invalid row, homepage did not load, browser crashed | Fix the row / URL, re-run with `--resume` |

`--resume` skips targets whose last status is `ok` or `skipped`. A check-only `ok`
does not count as done for a full run (the draft is still owed).

## Failure modes

| What fails | How we detect it | What the system does | What the human sees |
|---|---|---|---|
| Homepage is a block page (403/429, "Access Denied", Cloudflare challenge) | `detect_block()` on every page: HTTP status, page title, challenge markers in the HTML (`osivex/blocks.py`) | No axe scan, no verdict, no draft. Status `needs_manual`; row added to `out/manual-queue.csv` (org, url, reason, date), once per target per day | `BLOCKED: …` in the console; `needs_manual` in the summary; the manual queue path |
| A key page is blocked | Same detection | Page recorded as `blocked` and not counted; key-page discovery **stops** (no more knocking). If the verdict is SKIP → `needs_manual` (a SKIP from the homepage alone is not reliable). If worth contacting → draft, with a VERIFY item listing the unchecked pages | `key page … — blocked: Cloudflare challenge`; pages column "1 checked, 1 blocked" |
| Two key-page links lead to the same page (redirects, `/m/…` mobile URLs) | Final URL after navigation compared with pages already checked (`normal_url`) | Recorded as `duplicate` and not counted; next candidate tried | `key page … — duplicate: same page as …` |
| Homepage does not load (DNS, TLS, timeout) | Playwright raises; `PAGE_TIMEOUT_MS` (45 s) | Status `failed`; `findings.json` keeps the error | `Homepage failed: …` |
| A key page does not load or axe hangs on it | Playwright raises; axe wrapped in a `Promise.race` timer (`AXE_TIMEOUT_MS`, 60 s) | Page recorded as `failed`; next candidate tried; attempts capped at `max_pages + 1` | `key page … — failed: axe timed out after 60000 ms` |
| Browser crash / unexpected checker error | Exception from the check | This target `failed`; batch continues | `Check failed: …` |
| Claude API 429, 5xx, 529 overloaded, timeout, dropped connection | SDK exception type / status code (`osivex/retry.py`) | Retry up to 3 times, 2 s → 4 s → 8 s, honouring `retry-after` (max 30 s). Still failing → `needs_draft`, findings kept | `Claude API RateLimitError 429; retry 1/3 in 2s`; then `Writer failed …` if it never recovers |
| Claude API 400 / 401 / 403 / 404 | Status code | Never retried. `FatalAPIError` stops the batch; the current target is `needs_draft` | `STOPPED: Claude API error 401: the API key is missing or invalid (check ANTHROPIC_API_KEY in .env). Not retried.` plus a hint to use `--resume` |
| Model reply is not usable JSON | `_parse_json` raises | `needs_draft`, findings kept | `Writer failed: Model did not return JSON …` |
| Draft breaks a rule (banned word, extra link, price, WCAG number, exact count, length, subject without org) | `review_draft()` | Draft saved; status `needs_human`; problems at the top of the VERIFY list with `!!` | `needs_human` and the problems in the summary |
| `population` / `employees` is a number | `normalize_size()` | Converted (≥ 50,000 → `50k+`; ≥ 15 → `15+`), conversion logged | `Note: population 80380 -> 50k+` |
| `population` / `employees` is anything else | `normalize_size()` | Not guessed: treated as unknown, the run continues, VERIFY gets an item | `WARNING: population value 'about 80k' not recognized …` |
| Invalid row (no URL, unknown segment, Hire-C2C) | `Target.validate()` | This row `failed`; batch continues | `Invalid row: …` |
| Run log line cannot be read | JSON decode error | Line ignored by `--resume` | — |
| Tracker not configured (`OSIVEX_SHEET_ID` empty, no OAuth client file) | `open_tracker()` | `NullStore`; the run is unchanged | `Tracker skipped: OSIVEX_SHEET_ID not set` |
| Google sign-in needed with no terminal (CI) | `google_auth.get_credentials()` | No browser is opened; tracker skipped. In `--daily` the run fails (exit 1), see below | `WARNING: tracker unavailable: Google sign-in is needed but there is no terminal …` (on GitHub Actions: `… expired, was revoked or lacks a scope. On your Mac run …`) |
| Sheets API 429 / 5xx / dropped connection | Status code (`sheets.SHEETS` policy) | Retried like the Claude API (3 times, 2-4-8 s) | `Sheets API APIError 503; retry 1/3 in 2s` |
| Sheets API 400 / 401 / 403 / 404 | Status code | Not retried; the run still finishes; nothing written to the sheet; the sheet id is never printed | `Tracker skipped: not updated (Sheets API error 403: no access …). Nothing is lost: run python run.py --sync-tracker later.` |

## Where it is recorded

- `out/run-log.jsonl` — one line per target per step (`validate`, `check`,
  `threshold`, `contact_tool`, `contact`, `write`, `review`, `target`) with `org, url, step, status, reason,
  duration_s, timestamp, run_id, mode`. Blocked, failed and duplicate key pages get
  their own `check` lines. The `target` line is the final status used by `--resume`.
- `out/manual-queue.csv` — `org, url, reason, date` for every `needs_manual` target.
- `out/<org-slug>/findings.json` — per-page `status`, `reason` and `http_status`.

All of `out/` is git-ignored: it names real organizations.

## Tuning

| Setting | Default | Where |
|---|---|---|
| Page load timeout | 45 000 ms | `OSIVEX_PAGE_TIMEOUT_MS` / `checker.PAGE_TIMEOUT_MS` |
| axe run timeout | 60 000 ms | `OSIVEX_AXE_TIMEOUT_MS` / `checker.AXE_TIMEOUT_MS` |
| Extra key-page attempts | 2 | `checker.EXTRA_ATTEMPTS` |
| API retries / backoff / cap | 3 / 2 s doubling / 30 s | `retry.MAX_RETRIES`, `BASE_DELAY`, `MAX_DELAY` |
| Block titles and markers | see file | `osivex/blocks.py` |

## Contact finder limits (Stage 4)

The contact finder (`osivex/finder.py`) is the only part where the model takes several
steps on its own. Every limit is enforced by the loop in code, not by the prompt. Any
limit ends the search with `contact_not_found` and the limit as the reason; the
target's status does not change (a missing address does not make the check less
trustworthy), the tracker reason gets `no contact found: <reason>`, and the draft's
VERIFY list says to look for the address by hand.

| Limit | Value | Setting | When reached |
|---|---|---|---|
| Tool calls per target | 12 | `OSIVEX_FINDER_MAX_STEPS` | After the 12th call the model is told to finish; a 13th call stops the search: `step limit (12 tool calls) reached` |
| Page loads per target | 8 (cached pages are free) | `OSIVEX_FINDER_MAX_PAGES` | Further fetches return an error to the model ("page limit reached; decide with what you have") |
| Tokens per target (input + output, summed over every model call) | 150 000 | `OSIVEX_FINDER_MAX_TOKENS` | `token budget (150000) reached` |
| Wall-clock time per target | 180 s | `OSIVEX_FINDER_TIMEOUT_S` | `time limit (180 s) reached` |
| Tokens per run (all searches) | 1 500 000 | `OSIVEX_FINDER_BATCH_TOKENS` | Remaining targets are not searched (`batch token budget reached`); drafts still written, without To |
| Same tool call with the same input | 2 | `finder.Limits.repeat_limit` | A third time is a loop: `loop: the same … call repeated 3 times` |
| Model reply size | 8 000 tokens | `finder.MAX_TOKENS_PER_CALL` | `model reply cut off (max_tokens)` |

The planned values from Stage 1c changed after the first real run: the token budget
is counted over every call, and the history is re-sent each turn, so a 6-step search
used about 59 000 tokens. 150 000 per target is about $0.015 on Claude Haiku 5.5.

## Contact finder failure modes

| What fails | How we detect it | What the system does | What the human sees |
|---|---|---|---|
| Model returns an address that is on no fetched page (invented, "remembered", first.last@) | `contacts.verify_result`: the address must be in the extracted addresses of the source page, fetched this run | Rejected; `contact_not_found` | `no contact found: rejected: x@y.gov does not appear on <page>` |
| Model names a source page it never opened | Same check | Rejected | `rejected: source … was not fetched in this run` |
| Model asks for another site | `contacts.same_site` before any load | Not loaded; error returned to the model | `contact_tool` line with status `error` |
| A same-site link redirects to another site | Final URL checked after the load | Page not read, not cached as usable | `redirected to another site (…); not read` |
| Homepage or a page is a block page | `detect_block()` (Stage 1c) | Homepage blocked → no model call at all. Later block → no more page loads on that site | `no contact found: site blocked: …` |
| Last run was `needs_manual` | Run log / tracker status | `--find-contacts` skips the target; a normal run never reaches the finder | `Skipped: needs_manual site` |
| Name not on the source page | Same check | Address kept, name dropped, note in VERIFY | `Contact finder: name '…' not on the source page; not used` |
| Address on another domain (e.g. a city's second domain or a gmail.com box) listed as a contact on the organization's own page | Host comparison + `contacts.ownership_problem` (name / role word next to it) | Kept, flagged in VERIFY and the console | `address is on another domain (…); check it belongs to the organization` |
| Address on another domain with nothing tying it to the organization | `ownership_problem` | Rejected; `contact_not_found` | `rejected: x@other is on another domain (…) and <page> does not list it as a contact of <org>` |
| Address of the site builder ("Website by …", "Powered by …" right before it) | `ownership_problem` (`VENDOR_RE`) | Rejected | `rejected: … is the address of whoever built or hosts the site` |
| The target URL is a page on someone else's site (W3C BAD demo) and the model picks that site's address | `own_domains()` finds no own domain; the address is on the hosting site's domain | Rejected (the prompt also tells the model to finish not_found) | `rejected: wai-site-comments@w3.org belongs to w3.org, the site that hosts the page, not to City of CityLights` |
| Model stops without calling finish | No tool call in a reply | One reminder, then stop | `model stopped without calling finish` |
| Model settles for a general address while linked department pages (ADA, IT, communications, clerk) are unopened | `finder.department_links` on the pages seen | `finish` sent back once with up to 3 links, if a page load and two tool calls are left; the second general `finish` stands | `contact_tool` line `finish … sent_back` |
| Claude API 429 / 5xx / 401 | `retry.CLAUDE` | Same as the Writer: retried, or 401/400 stops the batch | Same as the Writer |
| Finder crashes (browser, bug) | Exception in the contact step | Treated as not found; the draft is still written | `Contact finder failed: …`; `no contact found: finder crashed: …` |
| An email typed by hand (targets.csv or tracker) | Checked before any search | No search; nothing replaced | `not searched: 1 email set by hand` in the summary |

Every tool call is a `contact_tool` line in `out/run-log.jsonl`, and the result a
`contact` line (`contact_found` / `contact_not_found`, steps, pages, tokens). The whole
trace is in `out/<org-slug>/contact.json`.

## Follow-ups and the daily run (Stage 5)

`python run.py --daily` runs unattended on GitHub Actions. It needs the sheet and
Gmail; without either it stops at once with exit code 1, so the job turns red and
GitHub emails Art. Errors print as `::error::…` lines (GitHub annotations).

| What fails | How we detect it | What the system does | What the human sees |
|---|---|---|---|
| Tracker not configured or unreadable (secret missing, sheet not shared, token expired) | `open_tracker()` returns a NullStore; `tracker.failed` after reading | `DailyError` before any work; exit 1 | `::error::Daily run failed: the tracker is required for --daily: …` |
| Google token expired, revoked or missing the Gmail scope | `GoogleAuthError` in CI | Same; the message says how to renew the secret | `… Google sign-in expired, was revoked or lacks a scope. On your Mac run python -m osivex.google_auth sheets gmail, then python scripts/print_github_secrets.py …` |
| Secret `OSIVEX_OAUTH_TOKEN_JSON` empty | Workflow step | Job stops before the run | `::error::Secret OSIVEX_OAUTH_TOKEN_JSON is missing` |
| Gmail signed in to another mailbox, or Gmail API off | `GmailDrafts.client()` (profile check) at the start | `DailyError`; exit 1 | `::error::Daily run failed: Gmail is required for --daily: …` |
| Gmail 401/403 during the run | Status code | Gmail off for the rest of the run; the run ends with exit 1 | `Daily run finished with errors: Gmail: …` |
| Claude API 401/400 (key invalid) during a target | `FatalAPIError` | No more new targets; tracker flushed; exit 1 | `Daily run finished with errors: stopped: Claude API error 401 …` |
| Sheet write fails after Gmail drafts were made | `FlushResult.skipped` | No more targets this run (a repeat could make a second draft); exit 1 | `Daily run finished with errors: tracker not written: …` — check Gmail Drafts against the sheet before the next run |
| Today's Gmail limit used up (`OSIVEX_GMAIL_DAILY_LIMIT`, per New York day, from Events) | `drafts_on()` + this run's count | Follow-ups deferred to the next run; no new targets taken | `follow-up N deferred: daily Gmail limit reached`; `still waiting (today's Gmail limit is used up)` |
| Follow-up due, but the follow-up draft is still in Gmail Drafts | `GET /drafts/{id}` returns 200 | Nothing drafted; reason updated | `follow-up 1 is still in Gmail Drafts: send it, or delete it and set Closed` |
| Follow-up draft deleted (not sent) | `GET /drafts/{id}` returns 404, the same as sent | Treated as sent; the timing continues | Art sets `Closed` to stop |
| First email's Gmail thread deleted | `create_draft` with threadId returns 400/404 | One retry without the thread | reason `NOT in the thread`; VERIFY note in `follow-up-N.txt` |
| No thread id stored (first email drafted before Stage 5) | `gmail_thread_id` empty | New draft "Re: <subject>" | reason `NOT in the thread` |
| No subject or no published address in the row | Row check | No follow-up | `follow-up due, but the tracker has no subject …` / `… no published email with its source` |
| Status changed by Art during the run (Replied, Closed…) | Compare-and-set at flush | Nothing written to that row | — (Art's value stays) |
| Address on a `Do not contact` row | `tracker.do_not_contact()` | No first email, no follow-up, new target skipped without work | `not drafted: … is on the Do not contact list` / `Skipped: … Do not contact list` |
| A new target crashes | Exception | That row `failed`; the run continues | `Error: …` |
| `follow_up_count` or `sent_at` typed wrongly | Parse error | Row skipped | `no follow-up: follow_up_count is not a number` |
| Two runs at once (cron and the button) | Workflow `concurrency` group | The second waits for the first | — |
| A run hangs | `timeout-minutes: 45` | Job cancelled; the sheet holds what was flushed after each step | Red job, GitHub email |
| A test or demo row in the sheet (status `Test`, or a `w3.org/WAI/demos/` URL) | `tracker.off_limits()` | Not taken as a new target, no contact search, no follow-up, no Gmail draft (also in runs by hand) | Summary line `N test / demo row(s) left alone`; `Gmail: not drafted: test / demo row (…)` |

The sheet is written after every step (sync / follow-ups / contacts / targets), so a
crash later in a run does not lose the record of drafts already in Gmail.

## Org finder (Stage 6)

`run.py --find-orgs` and the `orgs` step of `--daily` (osivex/org_finder.py). A
candidate whose website cannot be verified is added once as `needs_manual` with the
reason in `reason`; the finder never checks it again (dedup), Art fixes it by hand.

| What fails | How we detect it | What the system does | What Art sees |
|---|---|---|---|
| No source has a URL for the organization | Candidate with no URL | Never guessed: `needs_manual`, reason `no_url_in_source`, url empty | Row with empty url |
| Site blocks the honest User-Agent (Cloudflare, Access Denied) | `detect_block()` (same as the checker) | Next source URL; none left → `needs_manual`, `blocked: …` | `needs_manual: town-x.example: blocked: Cloudflare challenge` |
| Site does not load (DNS, certificate, 45 s timeout) or answers HTTP 4xx / 5xx | Playwright error / status | Next source URL; none left → `needs_manual`, `load_failed: …` | `load_failed: Page.goto: Timeout 45000ms exceeded.` |
| Page does not name the organization (stale or wrong URL in the source) | Title, site name, h1, header, logo alt (`org_verify.names_org`) | `needs_manual`, `name_not_on_page (title: '…')` | The page title it saw |
| Redirect to another, non-.gov domain | Final host vs. start host | `needs_manual`, `redirect_off_domain: a -> b` | Both hosts |
| Redirect onto a site already in the tracker | Final host in the known domains | Skipped, not added | `… is already in the tracker; skipped` |
| Organization already in the sheet (any status, incl. Closed / Do not contact / Test) | Normalized name or domain | Skipped before any page load | Count in the summary line |
| .gov registry download fails | Exception or no Florida rows | The copy in `data/fl/` is used | `.gov registry not fetched (…); using the copy in data/fl/` |
| `data/fl/` file missing | `load_snapshot()` | `--find-orgs` stops; in `--daily` the step fails, the targets step still runs, the job ends with exit 1 | `org finder failed: data/fl/cities.csv is missing (run python run.py --refresh-sources)` |
| `--refresh-sources`: a source is down or its format changed | HTTP error / no rows parsed | Nothing written; `data/fl/` stays as it was | `refresh failed, data/fl/ unchanged: …` |
| Too many failing sites in one run | `OSIVEX_ORG_FINDER_MAX_CHECKS` (30) | Stops checking | `stopped: OSIVEX_ORG_FINDER_MAX_CHECKS=30 reached` |
| New tracker columns do not fit the sheet grid | `columnCount` of the tab | The grid is widened (`appendDimension`) before the header is written | Nothing; the columns appear at the end |
| Tracker unavailable | `open_tracker()` | `--find-orgs` exits 1 (dedup needs every row); `--daily` fails at sync as before | `--find-orgs needs the tracker (OSIVEX_SHEET_ID)` |

## Job finder (Stage 7)

`run.py --find-jobs` and the `jobs` step of `--daily` (osivex/jobs.py). The Jobs tab is
append-only, so no failure can change a row Art already has.

| What fails | How we detect it | What the system does | What Art sees |
|---|---|---|---|
| No USAJOBS key yet | `USAJOBS_API_KEY` / `USAJOBS_EMAIL` empty | USAJOBS skipped; the boards still run; not an error | `WARNING: USAJOBS skipped: …`, `skipped: usajobs (…)` in the summary |
| USAJOBS refuses the key | HTTP 401 / 403 (not retried) | The other sources still run; the step reports an error; `--daily` exits 1 at the end | `job finder: USAJOBS: Job source error 401: the API key was refused …` |
| A board is down or rate-limits | HTTP 429 / 5xx / timeout | Retried 3 times (2 s, 4 s, 8 s); then that board is skipped for the run | `failed: greenhouse:oddball (…)` in the summary |
| A board token no longer exists | HTTP 404 | That board skipped | `failed: … 404: not found (the board token may have changed)` |
| The Jobs tab cannot be read | Sheets error in `read_jobs` | Nothing is appended (dedup needs every row); `--daily` reports `job finder failed`, targets still run | `job finder failed: …` |
| The model reason fails, is cut off or names an invented fact | API error, `max_tokens`, `job_reason.check` | The rule-based reason is used; a 401 stops the remaining model calls | `Model reason for '…' dropped: mentions what is not in the profile or the posting: NVDA` |
| Bad config (unknown ats, board without website, bad clearance) | `Sources.from_dict`, `Profile.from_dict` | The step stops before any request | `job finder failed: config/job_sources.toml: …` |
| Tracker unavailable | `open_tracker()` | `--find-jobs` exits 1; `--daily` fails at sync as before | `--find-jobs needs the tracker (OSIVEX_SHEET_ID)` |
