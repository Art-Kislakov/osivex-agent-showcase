# CLAUDE.md — OSIVEX Agent

Human-in-the-loop outreach helper for OSIVEX (manual accessibility audits: WCAG 2.1 AA,
Section 508, ADA; DHS Trusted Tester method). The agent PREPARES, Art VERIFIES and SENDS.
Overview: `README.md`. Lessons: `LESSONS.md`. Decisions: `DECISIONS.md`.

## Language

- **Everything stored in the repository is written in English:** documentation,
  `LESSONS.md`, `DECISIONS.md`, stage summaries (`docs/`), PR descriptions, code comments and
  commit messages. Natural, professional English, not word-for-word translation.
- Email drafts the agent generates are in English (US recipients).

## Hard rules (always apply, enforce in code, never weaken)

1. **Never send email.** No SMTP, no `messages.send`, no auto-send of any kind. Gmail API only
   with scope `gmail.compose`, creating drafts only. Art sends manually.
2. Two mailboxes, drafts only: info@osivex.com (Direct, Partner, Hire-1099/C2C) and Art's
   personal Gmail (Hire-W2).
3. Daily per-mailbox limits live in config: info@osivex.com 5–10/day first 2 weeks, then 15,
   then 20; personal Gmail 3–5 W2 emails/day. Code must refuse to exceed them.
4. axe findings are hints only. Every draft carries a VERIFY checklist with selectors for ANDI.
   Unconfirmed findings are removed; if nothing is confirmed, the target is skipped.
5. Never guess or construct email addresses. Only addresses published by the organization
   itself, with the source URL stored in the tracker.
6. A "stop" reply → permanent do-not-contact; never draft to that address again.
7. CAN-SPAM: every email from info@osivex.com must include a full physical postal address
   (P.O. Box or virtual) in the signature **before the first real send**. No real outreach
   until the address is in the signature.
8. Never publish a real organization's audit as an example or in the portfolio with its name.
   Demos use only W3C BAD (https://www.w3.org/WAI/demos/bad/) or synthetic pages.
9. No LinkedIn automation. The agent may only prepare note text.
10. Tone: help, not threat. Banned in drafts: "lawsuit", "sued", "you will be sued",
    "violation", "non-compliant", "illegal", any "guarantee" against lawsuits. Calm, peer-to-peer,
    one soft offer of a free check of 3 pages.
11. Links in emails ONLY, as short links on our own domain (never URL shorteners):
    - body: the sample report `https://osivex.com/sample` (`OSIVEX_SAMPLE_URL`, redirects to
      `/sample-report/`) — at most one link — plus the video link if there is one;
    - signature only: the Accessibility Audits & Remediation page `https://osivex.com/audits`
      (`OSIVEX_A11Y_URL`).
    Never the osivex.com homepage. Writer checks the link count on every draft.
12. Videos (Direct, Partner only) are links, never attachments. No video → checklist item
    "record video". No employer-owned equipment or licenses are ever used for OSIVEX.
13. Writer never puts a price in an email (price not decided yet).
14. Hire-C2C is disabled until the LLC is registered (planned effective 2027-01-01).

## Secrets

- `.env` locally, GitHub Secrets in Actions. Never commit keys. Never ask for keys in chat.
- `.env`, `.venv/`, `out/`, `vendor/axe.min.js` are git-ignored. `out/` may contain real
  organizations' results and must stay out of git.

## Stack

- Python 3.11+
- Playwright (Chromium) + axe-core 4.10.3 (`vendor/axe.min.js`, injected via `page.evaluate`),
  tags `wcag2a, wcag2aa, wcag21a, wcag21aa` only
- Claude API via `anthropic` SDK; model from `OSIVEX_MODEL` (default `claude-sonnet-5-5`)
- Google Sheets API via gspread, OAuth installed-app flow (`osivex/google_auth.py`, scope
  `spreadsheets`; service-account keys are blocked by org policy) — stage 2
- Gmail API (OAuth, `gmail.compose`, drafts only, same token as Sheets, mailbox checked
  to be info@osivex.com) — stage 3
- Manual `run.py`, later GitHub Actions on a schedule

## Tracks

| Track | Who | Mailbox | Checker | Video |
|---|---|---|---|---|
| Direct | Cities, counties, school districts, clinics | info@osivex.com | yes | yes |
| Partner | Web agencies (white-label, remediation) | info@osivex.com | yes | yes |
| Hire-1099 / Hire-C2C | 508 contractors | info@osivex.com, first person | no | no |
| Hire-W2 | Federal / health-IT / a11y firms | personal Gmail, first person | no | no |

`Segment` stays as detail: City, County, School district, Clinic, Web agency, 508 contractor.

## Layout

- `osivex/checker.py` — Playwright + axe on the homepage + key pages, findings merged by
  rule with their page, ranking (plain-language → impact → count), top 3
- `osivex/pages.py` — key-page discovery from homepage links (pure function)
- `osivex/blocks.py` — block-page detection (pure function); blocked sites go to manual review
- `osivex/retry.py` — retry policy per API (429/5xx retried, 400/401 stop the batch)
- `osivex/runlog.py` — `out/run-log.jsonl`, `out/manual-queue.csv`, `--resume`
- `osivex/threshold.py` — the "worth contacting" rule; all tuning at the top of the file
- `osivex/writer.py` — Claude API draft (JSON subject/body), signature, VERIFY checklist,
  banned-word check, `review_draft` (one finding; Partner names the client site, never
  "your homepage"; no NVDA, no "small"; a compliance date only with known facts)
- `osivex/evals/` — `python -m osivex.evals` (checker vs manual, finder, drafts
  before/after; `--offline` in CI, `--report` writes docs/evals.md + README table)
- `osivex/output.py`, `osivex/pipeline.py` — out/<org-slug>/ files; one target end to end
- `osivex/tracker.py` — `TrackerStore` interface, merge rules (human-owned columns,
  forward-only statuses), `MemoryStore`, `NullStore`, `open_tracker()`
- `osivex/sheets.py` — `SheetsStore` (only module importing gspread); `osivex/tracker_sync.py`
  — `--sync-tracker`; `osivex/google_auth.py` — OAuth token in `secrets/` (git-ignored)
- `osivex/gmail.py` — Gmail client, allow-list of four requests (profile, read one
  draft, create draft, update draft); the only module talking to Gmail. `osivex/gmail_drafts.py` — the Gmail
  step (Drafted only, published recipient, NOT READY line, kept drafts / `--regen`,
  limit `OSIVEX_GMAIL_DAILY_LIMIT`, `--gmail-pending`). `tests/test_never_send.py`
  fails on any way to send.
- `osivex/contacts.py` — contact rules (pure): address extraction, same-site check,
  `verify_result` (address only if on a page fetched this run; that page = source;
  `ownership_problem`: an address on another domain only if the organization's own
  page lists it as a contact, never the hosting site's or site builder's; even then it
  is only a **candidate** (`contact_candidate`, flag `third_party_domain`) that never
  fills email / To — Art confirms it; instruction-like text next to it rejects it;
  obfuscated "name [at] x [dot] gov" decoded only on the own domain, flag `obfuscated`).
  `osivex/fetcher.py` — finder browser. `osivex/finder.py` — the bounded agent
  (tools fetch_page / list_links / search_page / finish; limits `OSIVEX_FINDER_*`;
  hit rate). `osivex/contact_step.py` — when to search, fill-only-empty, `contact.json`,
  tracker events `contact_found` / `contact_not_found`. `osivex/finder_eval.py` +
  `evals/finder/` — finder eval set on saved pages (replayed in pytest; `--live` uses the
  real model)
- `osivex/followups.py` — follow-ups (pure `decide()`: sent_at, business days, max →
  Closed; templates in turn; same Gmail thread; compare-and-set on Art's statuses).
  `osivex/daily.py` — `run.py --daily` (sync → follow-ups → contacts → orgs → `To research`
  rows from the sheet → summary); the sheet is the state, fails loudly (exit 1).
  Rows with status `Test` or a W3C BAD demo URL (`tracker.off_limits`) are never
  touched by `--daily`, follow-ups or Gmail; runs by hand still work on them.
- `.github/workflows/tests.yml` (pytest on push / PR), `.github/workflows/daily.yml`
  (weekday cron + button, secrets only through env, `out/` artifact for 7 days).
  `scripts/print_github_secrets.py` — prints secret values locally for Art to paste.
- `osivex/org_sources.py` — org finder sources (Census, .gov registry, NCES, HRSA,
  Wikidata P856 as a candidate only), pure parsers, `build_candidates` (source URLs
  only, never constructed); `data/fl/` committed Florida extract (+ `SOURCES.md`),
  `--refresh-sources`; the .gov registry is fetched live with the copy as fallback.
  `osivex/org_verify.py` — a URL is accepted only if the page loads, is not blocked,
  does not leave for a non-.gov domain and names the organization (title / site name /
  h1 / header / logo); else `needs_manual` with the reason; `cms` / `overlay`
  detection. `osivex/org_finder.py` — dedup by name or domain against every row
  (Closed / Do not contact / Test / needs_manual never re-added), region then segment
  priority, `OSIVEX_ORG_FINDER_DAILY` (10) / `_MAX_CHECKS` (30) / `OSIVEX_ORG_REGION`,
  `OrgStep` for `--find-orgs [--dry-run]` (sheet read-only) and the `--daily` `orgs` step
- `osivex/job_sources.py` — job finder sources (USAJOBS API, public Greenhouse / Ashby
  boards; pure parsers, `config/job_sources.toml`, no scraping). `osivex/job_fit.py` —
  rules from `config/profile.toml` (fallback `config/profile.example.toml`, fake data) (relevance, W2/1099/C2C/contract, clearance, remote,
  score). `osivex/job_reason.py` — cheap-model fit_reason for the top 5 with a fact
  check (only profile facts + job text). `osivex/jobs.py` — append-only `Jobs` tab
  (Art owns status / notes), dedup by url and company+title, `OSIVEX_JOBS_DAILY` (15),
  `OSIVEX_JOBS_MAX_AGE_DAYS` (14), subcontractors -> Hire-1099 `To research` rows;
  `--find-jobs [--dry-run]` and the `--daily` `jobs` step
- `osivex/env.py` — loads the project `.env` (run.py does it at startup; set variables win)
- `run.py` — CLI: `python run.py <url> --org "…" --segment City [--contact Name] [--video link] [--max-pages 3] [--check-only]`
  or `python run.py --targets targets.csv [--resume] [--no-contacts]` (git-ignored; see
  `targets.example.csv`), or `--find-contacts [--refind]` (contact search only),
  `--follow-ups`, `--daily`, `--find-orgs [--dry-run] [--limit N] [--region R]`,
  `--refresh-sources`, `--find-jobs [--dry-run] [--limit N]`.
  Failure modes and target statuses: `docs/failure-handling.md`
- `README.md` — the project for reviewers (what, architecture, safety, evals);
  `docs/operations.md` — every command and option, tracker, Gmail, finders, follow-ups,
  cloud schedule and secrets
- `setup.sh` — venv, deps, Playwright Chromium, downloads axe-core

## Workflow

- Each stage is done in its own branch `stage-N-name` (e.g. `stage-1-writer-v2`). Never commit
  to `main` directly. Commit step by step inside the branch.
- At the end of a stage: push the branch and open a Pull Request with a description and a
  plain-language explanation of the changes (in English, like everything in the repo).
- After every stage, update `LESSONS.md` (what went wrong / what we learned) and `DECISIONS.md`
  (choices made and why).
- Each stage ends with a working result and a commit. Start the next stage only after the
  previous one works on real data, and ask Art before starting a new stage.
- Tests: pytest, no network and no API calls in unit tests (stub axe results and the client).
