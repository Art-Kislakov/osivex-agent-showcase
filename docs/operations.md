# Operations

How to run and operate the agent day to day: every command and option, the Google
Sheets tracker, Gmail drafts, the org, job and contact finders, follow-ups and the
scheduled cloud run. For what the project is and how it is built, see the
[README](../README.md); for failure modes, [failure-handling.md](failure-handling.md).

## Commands and options

Requires Python 3.11+ (macOS or Linux).

```bash
bash setup.sh                      # venv, dependencies, Chromium, axe-core
cp .env.example .env               # then add ANTHROPIC_API_KEY
source .venv/bin/activate           # run.py reads .env itself, from any terminal

# Check only (no API key needed), on the W3C "Before and After" inaccessible demo
python run.py https://www.w3.org/WAI/demos/bad/before/home.html \
    --org "City of CityLights" --check-only

# Full run: check + threshold + draft
python run.py https://www.w3.org/WAI/demos/bad/before/home.html \
    --org "City of CityLights" --track Direct --segment City --population 50k+

# Batch: one row per target, bad rows are skipped, summary table at the end
python run.py --targets targets.example.csv --check-only

# Re-run only what is not finished yet (everything except ok / skipped)
python run.py --targets targets.csv --resume

# Rebuild the Google Sheet tracker from local results (safe to repeat)
python run.py --sync-tracker

# Gmail drafts still owed from earlier runs (limit reached, Gmail failed)
python run.py --gmail-pending

# Only look for missing contacts (targets with an empty email); no check, no draft
python run.py --targets targets.csv --find-contacts

# Only follow-ups: record sent_at, draft due follow-ups in Gmail, close rows with no reply
python run.py --follow-ups

# The scheduled run, as GitHub Actions runs it (works from the sheet alone)
python run.py --daily

# New Florida organizations into the tracker: first see what would be added
python run.py --find-orgs --dry-run
python run.py --find-orgs [--limit 10] [--region south-fl|south-fl-only|statewide]

# Download the Florida source data again (then review and commit data/fl/)
python run.py --refresh-sources

# Jobs and subcontract leads into the Jobs tab: first see what would be added
python run.py --find-jobs --dry-run
python run.py --find-jobs [--limit 15]
```

Options: `--max-pages N` (default 3, including the homepage), `--track`
(Direct, Partner, Hire-1099, Hire-W2), `--segment`, `--population` and
`--employees` (a number or a category), `--contact` (first name for the greeting),
`--email` with `--email-source` (recipient as published by the organization, and the
page it is on), `--video`, `--resume`, `--no-tracker`, `--sync-tracker`,
`--no-gmail`, `--regen`, `--gmail-pending`, `--find-contacts`, `--refind`,
`--no-contacts`, `--follow-ups`, `--daily` (takes `--no-contacts`), `--find-orgs`
(takes `--dry-run`, `--limit`, `--region`), `--refresh-sources`, `--find-jobs`
(takes `--dry-run`, `--limit`).
targets.csv takes the same columns: `org,url,track,segment,population,employees,
contact,email,email_source,video,built_for`.
Results go to `out/<org-slug>/`, which is git-ignored.

Demos and examples use only the W3C BAD demo or synthetic pages; results for real
organizations are never published.

## Tracker (Google Sheets)

Optional. With `OSIVEX_SHEET_ID` empty the run works as before and prints
`Tracker skipped: OSIVEX_SHEET_ID not set`.

The sheet has two tabs, created by the code if missing:

- **Organizations**: one row per target (key: org + url). `org, url, track, segment,
  population, employees, contact, contact_role, email, email_source, status, verdict,
  reason, pages_checked, blocked_pages, draft_path, gmail_draft_id, gmail_draft_link,
  gmail_thread_id, gmail_message_id, subject, video, sent_at, follow_up_count,
  last_follow_up_at, follow_up_draft_id, follow_up_sent_at, last_checked, updated_at,
  notes` (in an existing sheet new columns are added at the end). Columns are found by
  name, so they can be reordered and extra columns can be added. The header row is
  frozen; `status` has a dropdown with every status (a value outside the list gets a
  warning mark but is accepted). Statuses are compared ignoring case.
- **Events**: append-only log. `timestamp, org, url, event, details`.

The code never deletes a tab: the default `Sheet1` stays until you remove it.

What the agent may change:

| Column | Rule |
|---|---|
| `notes` | Never |
| `track`, `segment`, `population`, `employees`, `contact`, `contact_role`, `email`, `email_source`, `video` | Only when empty |
| `status` | Agent statuses only move forward: `To research < failed < needs_manual < needs_draft < skipped < needs_human < Needs video < Drafted`. `Ready to send`, `Replied`, `Closed`, `Do not contact`, `Test` (or anything else typed by hand) are never touched. The one exception: follow-ups move `Sent → Follow-up → Closed` (see Follow-ups) |
| `verdict`, `reason`, `pages_checked`, `blocked_pages`, `draft_path`, `gmail_draft_id`, `gmail_draft_link`, `gmail_thread_id`, `gmail_message_id`, `subject` | Together with the status; a worse re-run only updates `last_checked` (and logs an event) |
| `sent_at`, `follow_up_count`, `last_follow_up_at`, `follow_up_draft_id`, `follow_up_sent_at` | Follow-ups only, and only while the status is still the one the agent read (compare-and-set at write time). `sent_at` is written once |

All changes are written once at the end of the run (also after a fatal stop), right
after re-reading the sheet, so edits made during the run are kept. If the sheet
cannot be reached, the run still finishes; `python run.py --sync-tracker` writes the
missing rows and events later from `out/`.

Setup (once):

1. In the Google Cloud project: enable the **Google Sheets API**; create an OAuth
   client of type **Desktop app** (consent screen: Internal). Download its JSON to
   `secrets/oauth-client.json`. `secrets/` is git-ignored.
2. Create a Google Sheet with the same Workspace account and put its id (the part of
   the URL between `/d/` and `/edit`) into `.env` as `OSIVEX_SHEET_ID`.
3. Run `python -m osivex.google_auth`. The browser opens once; approve access. The
   token is saved to `secrets/token.json` (mode 0600) and refreshed automatically.
   Then `python run.py --sync-tracker` fills the sheet from `out/`.

Scopes: `spreadsheets` and, from Stage 3, `gmail.compose` (one token for both, signed
in as info@osivex.com). To add Gmail to an existing token:
`python -m osivex.google_auth sheets gmail` (the browser opens once).

## Gmail drafts

The agent never sends email. For every target whose tracker status is `Drafted`
(Direct or Partner with a video, Hire-1099) it creates a draft in **Gmail Drafts of
info@osivex.com**; Art reviews it, verifies the findings in ANDI and sends it by hand.

- **Never sent.** The scope `gmail.compose` would allow sending, so `osivex/gmail.py`
  knows exactly four requests (read the mailbox address, read one draft — only to see
  whether it is still in Drafts —, create a draft, update a draft) and refuses
  anything else; `tests/test_never_send.py` fails if a send call,
  a send endpoint, SMTP or a wider scope appears anywhere in the code.
- **Right mailbox only.** Before the first draft the signed-in address is checked;
  anything other than info@osivex.com means no drafts at all.
- **Not for Gmail:** `Needs video` (add the video link and regenerate first), Hire-W2
  (sent by hand from the personal Gmail), Hire-C2C (disabled), `needs_human`, and any
  row whose status is yours (`Ready to send`, `Sent`, `Replied`, `Follow-up`,
  `Closed`, or anything typed by hand).
- **The message:** plain text, From info@osivex.com, subject, body and signature exactly
  as the Writer made them. The VERIFY list stays in `draft.txt`, not in the email.
- **Recipient:** only an address the organization published, given as `email` with
  `email_source` (in targets.csv, `--email/--email-source`, or typed into the tracker).
  No address → the draft has an empty To, and the reason and VERIFY list say so.
- **Postal address (CAN-SPAM):** set `OSIVEX_POSTAL_ADDRESS` in `.env` (a P.O. Box or
  virtual address with ZIP). Until then every Gmail draft starts with
  `[NOT READY TO SEND: add postal address]` and the tracker reason says so.
- **No duplicates, your edits are safe.** The draft id goes to the tracker
  (`gmail_draft_id`, plus a `gmail_draft_link` that opens it) and to
  `out/<org>/gmail-draft.json`. A re-run keeps an existing Gmail draft as it is;
  `--regen` replaces its text (your edits there are lost), and only when the tracker
  can be read. A draft that is no longer in Gmail (sent or deleted) is never recreated
  automatically; clear `gmail_draft_id` to get a new one.
- **Limit:** at most `OSIVEX_GMAIL_DAILY_LIMIT` (default 5) new drafts per calendar day
  in New York time, counted across runs from the Events tab, first emails and
  follow-ups together; the rest get "Gmail draft deferred" in the reason. `python
  run.py --gmail-pending` makes them later from `out/` without running the checker or
  the Writer again.
- **Do not contact:** an address on any row with status `Do not contact` is never
  drafted to, whatever the organization.
- **Test rows:** a row with status `Test`, or any row for the W3C BAD demo
  (`w3.org/WAI/demos/...`), never gets a Gmail draft.
- **Thread:** the first email gets our own Message-ID; its Gmail thread id, that
  Message-ID and the subject go to the tracker, so a follow-up can join the thread.
- **Failures** never stop the run: the status stays `Drafted`, the reason starts with
  "Gmail draft failed". A 401/403 switches Gmail off for the rest of the run.
- **Off:** `--no-gmail`; without an OAuth client or token the step is skipped with one
  line. `--check-only` never touches Gmail.

## Org finder

`run.py --find-orgs` (and the `orgs` step of `--daily`) adds new Florida organizations
to the tracker with status `To research`, so the daily run has work without a
hand-built `targets.csv`.

- **Sources** (`data/fl/SOURCES.md`): Census Vintage 2025 (cities, counties, population,
  each city's county), NCES Common Core of Data (school districts and their websites),
  HRSA health center sites (clinics and their websites), the CISA .gov registry (city
  and county domains, fetched live) and Wikidata P856 (official website, a candidate
  only). All public domain or CC0. `--refresh-sources` downloads them again.
- **Verification:** a URL is accepted only if the page loads with the honest
  User-Agent, is not a block page, does not redirect to another non-.gov domain, and
  names the organization in its title, site name, h1, header or logo. Otherwise the
  row is `needs_manual` with the reason (`no_url_in_source`, `blocked`, `load_failed`,
  `name_not_on_page`, `redirect_off_domain`). No URL is ever guessed.
- **Facts:** `segment` (City, County, School district, Clinic), `population` (`50k+` /
  `under-50k`; a school district takes its county's), no population or employees for
  clinics (the Writer uses the neutral line). `source` says where the organization and
  the URL came from, `verified` the date.
- **Dedup:** by normalized name or domain against every row of the sheet, whatever its
  status: Closed, Do not contact, Test and needs_manual rows are never added again.
- **Order and limits:** Palm Beach, Broward, Miami-Dade first (50k+ cities, smaller
  cities, counties, school districts, clinics), then the rest of Florida.
  `OSIVEX_ORG_FINDER_DAILY` (10, 0 = off) new rows per run,
  `OSIVEX_ORG_FINDER_MAX_CHECKS` (30) sites checked per run, `OSIVEX_ORG_REGION`.
- **Platform and overlay:** `cms` (CivicPlus, Granicus, Revize, WordPress, …) and
  `overlay` (AudioEye, UserWay, accessiBe, …) columns; a CivicPlus row gets "check
  mega-menu keyboard" in notes.
- **Dry run:** `--dry-run` reads the sheet read-only (not even the new columns are
  added) and writes the list to `out/org-finder.csv`.

## Job finder

`run.py --find-jobs` (and the `jobs` step of `--daily`) collects relevant jobs into the
**Jobs** tab of the tracker; Art decides and applies by hand.

- **Sources:** the USAJOBS Search API (needs a free key: request it at
  https://developer.usajobs.gov/apirequest/ with info@osivex.com, then set
  `USAJOBS_API_KEY` and `USAJOBS_EMAIL`; without them USAJOBS is skipped with a
  warning) and the public Greenhouse / Ashby job boards of the companies in
  `config/job_sources.toml`. Companies without a public feed are listed there under
  `[[manual]]`; the `--daily` summary shows them on Mondays. No LinkedIn, Indeed or
  scraping.
- **Fit:** `config/profile.toml` (in this copy the fake `config/profile.example.toml`) holds the facts, skills, weights and relevance
  rules. `fit_score` is rules only; the top 5 jobs (`OSIVEX_JOBS_REASON_MAX`) get a
  one- or two-sentence `fit_reason` from `claude-haiku-5-5` (`OSIVEX_JOBS_MODEL`),
  dropped if it names anything that is in neither the profile facts nor the posting,
  credits you with a skill the facts do not list, or calls a listed skill missing.
- **Jobs tab:** `found_at, source, company, title, location, remote, type, clearance,
  url, posted, fit_score, fit_reason, status, notes`; `status` (New, Applied, Skipped,
  Interview, Rejected, Offer) and `notes` are yours. The agent only appends: it never
  changes a row. Dedup by URL and by company+title; jobs older than
  `OSIVEX_JOBS_MAX_AGE_DAYS` (14) are skipped; at most `OSIVEX_JOBS_DAILY` (15, 0 = off)
  new rows a run, best first.
- **Hire-1099 leads:** a company marked `subcontractor = true` with a relevant non-W2
  job is added to Organizations as Hire-1099, `To research`, with its own website as
  url; then the usual contact finder, Writer and Gmail draft. Hire-W2 never gets a draft.
- **Dry run:** `--dry-run` reads the sheet read-only and writes the list to
  `out/jobs.csv` (the model reasons are still made, at most 5 calls).

## Contact finder

A target worth contacting that has no `email` (neither in targets.csv nor typed into
the tracker) gets a contact search on its own website before the Writer runs. It is
the one agentic part of the project: the model decides which page to open next, the
code decides what is allowed.

- **Roles, best first:** ADA / 504 / accessibility coordinator → IT director /
  webmaster → communications / PIO → city clerk (practice manager for clinics) →
  a general info@ address. The role found goes to the `contact_role` column.
- **Only published addresses.** An address is accepted only if it appears verbatim
  on a page the finder fetched in this run, and `email_source` is that page. An
  address the model "remembers" or builds (first.last@) is rejected in code. A name is
  kept only if it is on the same page.
- **Only the organization's own address.** An address on another domain is accepted
  only when the organization's own page lists it as a contact (a city's clerk page
  with `cityclerk@<the city's second domain>`), and is flagged for you to check. The
  address of a site that only hosts the page (W3C under its BAD demo) or of the
  company that built the site ("Website by ...") is rejected.
- **Only the organization's site.** Same host or its subdomains; a link or redirect to
  another site is not read. No web search. A block page stops the search (never get
  around bot protection); `needs_manual` sites are not searched.
- **Limits in code** (`.env`): `OSIVEX_FINDER_MAX_STEPS` 12 tool calls,
  `OSIVEX_FINDER_MAX_PAGES` 8 page loads, `OSIVEX_FINDER_MAX_TOKENS` 150 000 per
  target, `OSIVEX_FINDER_TIMEOUT_S` 180, `OSIVEX_FINDER_BATCH_TOKENS` 1 500 000 per run,
  the same call a third time = a loop. Any limit → `contact_not_found` with the reason.
- **Cheap by default:** `OSIVEX_FINDER_MODEL=claude-haiku-5-5`, effort low; pages are
  cached for the run; a found contact is saved in `out/<org>/contact.json` and reused.
- **Your values win.** Only empty fields are filled (email, email_source, contact,
  contact_role). A miss never changes the status: the reason gets
  `no contact found: <why>` so you know where to look by hand.
- **Recorded:** every tool call in `out/run-log.jsonl` (`contact_tool`), the result as
  `contact` with `contact_found` / `contact_not_found`, the same events in the tracker,
  and the run summary prints the hit rate (found / searched), the role hit rate
  (found contacts in a priority role, not a general info@) and tokens with cost.
- **Departments before info@.** A general address is accepted only after the linked
  ADA / IT / communications / clerk pages were opened, or when no page loads are left.
- **Modes:** on in a normal run; `--no-contacts` turns it off; `--check-only` never
  searches; `--find-contacts` searches only (empty email, not `needs_manual`) and
  retries earlier misses; `--find-contacts --refind` also searches again where the
  finder found a contact (only cells the agent filled and you did not change are
  replaced; a new miss keeps the earlier contact). Verify every address on its source page before sending.

### Finder eval

`evals/finder/cases.json` holds labelled cases on saved pages (`evals/finder/pages/`):
the W3C BAD demo (expected: not found) and three cities with the structure of the
Stage 4 cities (synthetic names and addresses). Each case carries recorded model
answers ("replays") that pytest runs through the real finder code, so a rule change
that would accept the wrong address fails the tests.

```bash
python -m osivex.finder_eval          # replay the recorded answers (free, offline)
python -m osivex.finder_eval --live   # the real model on the saved pages (costs tokens)
```

Run `--live` when the finder prompt or model changes. Add a case whenever a real run
gets a contact wrong.

## Follow-ups

The agent cannot read the inbox, so it goes by the statuses you set:

1. You send the first email and set **Sent**. The next run records `sent_at` (once).
2. After `OSIVEX_FOLLOWUP_DAYS` (default 5) business days (Mon–Fri, New York date)
   with the status still Sent, a follow-up draft appears in Gmail, in the same thread
   ("Re: <subject>", In-Reply-To the first email). Status → **Follow-up**,
   `follow_up_count` +1. Check the inbox first; if they replied, set **Replied** and
   delete the draft.
3. Each run looks whether that follow-up draft is still in Gmail Drafts (a read-only
   request). Still there → nothing happens, the reason says "still in Gmail Drafts".
   Gone (404 = you sent it **or deleted it**) → `follow_up_sent_at` is recorded and
   the clock starts again.
4. N business days later: the next follow-up, or, after `OSIVEX_FOLLOWUP_MAX`
   (default 2) follow-ups, status **Closed** with reason "no reply after 2
   follow-up(s)".

- **Deleted a follow-up and don't want to write again? Set Closed.** Gmail cannot tell
  a deleted draft from a sent one, so otherwise the agent continues as if it was sent.
- **Replied**, **Closed**, **Do not contact** are never touched. If you change a status
  while a run is going, your value wins (the agent writes only if the status is still
  the one it read).
- **Do not contact**: after a "stop" reply, set this status. That address never gets a
  draft again (first email or follow-up), for any organization, checked by address
  across all rows.
- No follow-ups for **Hire-W2** and **Hire-C2C** (`sent_at` is still recorded).
- No follow-ups (and no `sent_at`) for a test / demo row (status `Test`, or a W3C BAD
  demo URL).
- The text comes from fixed templates (no API), 40–70 words, used in turn (three
  "checking in" variants, two "last note" variants per track). Same checks as a first
  email: no banned words, no price, the sample link only, the signature, the NOT READY
  line while the postal address is missing.
- No thread id stored (first emails drafted before Stage 5): the follow-up is a new
  draft "Re: <subject>" and the reason says "NOT in the thread". `python run.py
  --sync-tracker` on the Mac that made the first drafts fills `subject`, thread id and
  Message-ID from `out/` where it can.
- Follow-ups and new first emails share `OSIVEX_GMAIL_DAILY_LIMIT`; follow-ups go first.

## Cloud schedule (GitHub Actions)

> **Showcase copy:** `.github/workflows/daily.yml` is not included here (it needs the
> private repository's secrets). This section describes it as it runs there.

`.github/workflows/daily.yml` runs `python run.py --daily` on weekdays at 13:30 UTC
(8:30 New York time in winter, 9:30 in summer), and whenever you press **Run
workflow** (Actions → Daily run). Two runs never overlap. Your Mac can be off.

What one run does, in order: sync (open the sheet, read the Do not contact list and
today's draft count, sign in to Gmail) → follow-ups → contact search for drafted rows
that never had one → new organizations (org finder) → jobs into the Jobs tab and
Hire-1099 leads (job finder) → rows with status **To research** from the sheet (not
targets.csv), plus **Needs video** rows once you put a link in the `video` column →
a short summary at the end of the log. It stops taking new rows when
`OSIVEX_DAILY_MAX_TARGETS` (default 10) is reached or today's Gmail limit is used up.

**Test and demo rows.** Set status **Test** on a row you use for trying things out:
the scheduled run, follow-ups and the Gmail step leave it alone (the summary counts
them as "test / demo rows left alone"). A row whose URL is the W3C BAD demo
(`w3.org/WAI/demos/...`) is treated the same way even without the status. A run by
hand (`python run.py <url>`, `--targets`, `--find-contacts`) still works on them: check,
draft and contact search write `out/` as usual, only Gmail is skipped.

The runner starts empty every time: **the sheet is the state.** `out/` (findings,
drafts, run log) is uploaded as an artifact for 7 days (Actions → the run →
Artifacts) to review the VERIFY lists; nothing a later run needs lives only there.

If the run fails (sheet or Gmail unreachable, Google sign-in expired, Claude API key
invalid) the job ends red with a one-line error, and GitHub emails you.

### Secrets to create (once)

GitHub → the repository → **Settings → Secrets and variables → Actions → New
repository secret**. On your Mac, in a normal terminal window (not through an AI
assistant), print the values:

```bash
source .venv/bin/activate
python -m osivex.google_auth sheets gmail     # only if the token lacks Gmail or expired
python scripts/print_github_secrets.py         # prints each name and its value
```

| Secret | Value | Required |
|---|---|---|
| `ANTHROPIC_API_KEY` | from `.env` | yes |
| `OSIVEX_SHEET_ID` | from `.env` | yes |
| `OSIVEX_OAUTH_TOKEN_JSON` | `secrets/token.json`, one line (Sheets + Gmail drafts, info@osivex.com) | yes |
| `OSIVEX_OAUTH_CLIENT_JSON` | `secrets/oauth-client.json`, one line | recommended |
| `OSIVEX_POSTAL_ADDRESS` | from `.env`; until set, every draft has the NOT READY line | before real sends |
| `USAJOBS_API_KEY`, `USAJOBS_EMAIL` | from `.env` (job finder); without them USAJOBS is skipped | optional |

Optional **Variables** (same page, Variables tab; empty = the default):
`OSIVEX_GMAIL_DAILY_LIMIT` (5), `OSIVEX_FOLLOWUP_DAYS` (5), `OSIVEX_FOLLOWUP_MAX` (2),
`OSIVEX_DAILY_MAX_TARGETS` (10), `OSIVEX_DAILY_MAX_CONTACTS` (5), `OSIVEX_MODEL`,
`OSIVEX_ORG_FINDER_DAILY` (10; 0 turns the org finder off), `OSIVEX_ORG_FINDER_MAX_CHECKS`
(30), `OSIVEX_ORG_REGION` (south-fl), `OSIVEX_JOBS_DAILY` (15; 0 turns the job finder
off), `OSIVEX_JOBS_MAX_AGE_DAYS` (14), `OSIVEX_JOBS_REASON_MAX` (5), `OSIVEX_JOBS_MODEL`.
Raise the Gmail limit by the rule 3 schedule (10, then 15, then 20).

How the secrets are protected: they reach the job only as environment variables of
the steps that need them; the sign-in files are written to `secrets/` with owner-only
permissions, never printed, deleted at the end of the job, and `secrets/` is outside
`out/`, the only uploaded folder. GitHub also masks secret values in the log.
`tests/test_workflows.py` checks the workflow for these rules.

**When the Google sign-in stops working** (the run fails with "Google sign-in expired,
was revoked or lacks a scope"): run `python -m osivex.google_auth sheets gmail` on
the Mac, then `python scripts/print_github_secrets.py OSIVEX_OAUTH_TOKEN_JSON`, and
update that secret. With an Internal consent screen the token does not expire on its
own; it stops working if you revoke access or change the Google password.

**Run it now:** Actions → Daily run → Run workflow. **Change the time:** edit the
`cron:` line in `.github/workflows/daily.yml` (always UTC). **Pause it:** Actions →
Daily run → ⋯ → Disable workflow.

**Cost:** about 2 minutes of setup plus about 1–1.5 minutes per new target, so roughly
10–15 minutes a run, about 22 runs a month: 250–350 minutes, plus about 1 minute per
test run. GitHub Free includes $12 of Actions compute a month for private
repositories, about 2,000 minutes on the standard Linux runner ($0.006 a minute), and
500 MB of artifact storage. Claude API costs are separate.

## What the tests cover

```bash
python -m pytest -q
```

938 tests (4 skipped in this copy: the daily workflow checks) cover ranking and decorative-image filtering, merging findings across
pages, key-page discovery, the threshold, output files (including protection of
manually filled `verify.csv`), batch error handling, prompt building and every
draft check, plus every failure mode: blocked homepages and key pages, Cloudflare
titles, duplicate pages after redirects, API 500 then success, API 401, Writer
failure, `--resume` and invalid population values; and the tracker rules
(human-owned columns, forward-only statuses, de-duplicated events, a repeated
`--sync-tracker`) against an in-memory store and a fake spreadsheet; the Gmail step
(which targets, recipient, NOT READY line, kept drafts, `--regen`, the limit,
failures, wrong mailbox) against a fake Gmail client, and a guard that fails if any
way to send email appears in the code; and the contact finder with a scripted fake
model and fake pages (found on a staff page, only info@, an invented address
rejected, a cross-domain link or redirect blocked, another organization's address
rejected (W3C under its demo, the site builder), a second city domain on the city's own
page kept, a general address sent back
while department pages are unopened, `--refind` keeping Art's edits, step / page / token / time limits,
loops, a blocked site, values typed by hand kept); follow-ups (sent_at once, business
days in New York time, the draft still in Drafts or gone, the next one or Closed, Do not
contact across rows, W2 / C2C skipped, every template against the email rules, the
thread and its fallback, Art's edit during a run winning); the daily limit shared
across runs and with first emails; `--daily` step order, targets from the sheet and
required tracker and Gmail, with fakes; and the workflows (secrets only through env,
never echoed, only `out/` uploaded) and a check that no secret value reaches `out/` or
the log; the finder eval set replayed on saved pages (the W3C BAD demo and three
cities); `Test` / demo rows left alone by `--daily`, follow-ups and Gmail; every
workflow action on a Node.js 24 version; the org finder on fixture files (every source
parser, the committed snapshot, website verification pass / fail, cms and overlay,
dedup including the cities already in the tracker and every status, priority, region, the
daily cap, the daily step and a read-only sheet for `--dry-run`); the job finder on
fixture files (USAJOBS, Greenhouse and Ashby parsers, type and clearance rules, scoring,
the model reason's fact check, dedup, age, cap, Hire-1099 leads, the append-only Jobs
tab, the daily step and `--find-jobs`). No test touches the network, Google or the
Claude API, and none can write to the real `out/` folder.
