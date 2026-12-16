# Stage 7 — Summary (job finder)

Branch `stage-7-job-finder`. No email was sent. After two read-only dry runs on Art's
sheet, the first real `python run.py --find-jobs` (2026-12-15, with Art's go-ahead)
created the Jobs tab and wrote two rows (section 4). Each morning the agent can now collect relevant jobs and subcontract leads
into a new **Jobs** tab; Art decides and applies by hand.

## 1. Sources and their terms (checked 2026-12-15, approved by Art)

| Source | What | Terms |
|---|---|---|
| USAJOBS Search API (OPM) | Federal jobs: `Keyword` "Section 508", "Trusted Tester", "accessibility tester", "508 compliance", and "accessibility" in series 2210; Public jobs, posted in the last N days | Free key (https://developer.usajobs.gov/apirequest/). Public data "may be copied, stored, reformatted, adapted, analyzed, published, redistributed", commercial use included, no OPM approval needed. Do not share the key, get around rate limits, put an unreasonable load on the service, or present the data as official. The `User-Agent` must be the email the key was requested with (info@osivex.com). Up to 500 rows per page, 10,000 per query. |
| Greenhouse Job Board API | `boards-api.greenhouse.io/v1/boards/<token>/jobs?content=true` | GET is public, no key; only applying needs auth. "Requests may be rate limited." |
| Ashby Posting API | `api.ashbyhq.com/posting-api/job-board/<token>` | GET is public, no key. Jobs with `isListed: false` are skipped ("only via direct link"). |

Boards (each token checked against the board's own company name):

| Company | Board | Hire-1099 subcontractor |
|---|---|---|
| Level Access | Greenhouse `levelaccess` | yes |
| Ad Hoc | Ashby `ad-hoc` | yes |

(This copy keeps these two example boards, one per ATS; the working repository lists
seven, five of them subcontractors and one W2-only product company.)

Excluded: accessiBe (overlay vendor, Art's decision); Ashby `fable` is Fable Security,
not Fable the accessibility company (makeitfable.com/careers is 404).

No public feed, so never fetched (listed in the `--daily` summary on Mondays for a look
by hand): eleven companies in the working repository, one example (Deque) in this
copy. LinkedIn, Indeed and Glassdoor are not used at all.

## 2. What changed

| # | Task | Status | Notes |
|---|---|---|---|
| 1 | Config | Done | `config/profile.toml`: the candidate's confirmed professional facts (no contacts or employer names; real gaps such as Postman, CI/CD and Tosca kept out; this copy ships a fake `config/profile.example.toml` instead), skills with weights and patterns, scoring, relevance. `config/job_sources.toml`: USAJOBS queries, boards (`company`, `ats`, `token`, `website`, `subcontractor`), the by-hand list. Nothing about the profile is in the code. |
| 2 | Sources | Done | `osivex/job_sources.py`: pure parsers for USAJOBS, Greenhouse and Ashby into one `Job`; HTTP through the shared retry policy (429 / 5xx retried). A failing source is reported and the others run; a refused USAJOBS key (401 / 403) is an error for the summary. No key = USAJOBS skipped with a warning. |
| 3 | Fit rules | Done | `osivex/job_fit.py`: relevance (title, or at least two specific description hits; sales / marketing / "resume drop" titles out), type (W2 / 1099 / C2C / contract / not stated: a federal job is W2; "contingent upon contract award" and the EEO "the contractor will not discharge" line are not contract work), clearance (Public Trust / Secret / Top Secret / "background check"), remote, Florida. Score 0–100: skill weights, title bonus, remote or Florida +15, on-site elsewhere −30, a clearance above Public Trust −40; below `min_score` (25) not added. |
| 4 | Model reason | Done | `osivex/job_reason.py`: `claude-haiku-5-5` (`OSIVEX_JOBS_MODEL`) writes one or two sentences for at most `OSIVEX_JOBS_REASON_MAX` (5) jobs. It sees only the profile facts and the job text. Checked in code: short, one paragraph, and every "claim term" (a certification, tool, clearance, degree, N years) must be in the facts or the job text; a claim term that is only in the job text may appear only in a clause that calls it a gap ("none of which appear in the profile"), and a gap clause may not name a profile skill (so no "lacks Selenium"; another product such as "Oracle SQL Developer" is not the profile's "SQL"). Otherwise the rule-based reason stays. At most 400 characters. The score never changes. |
| 5 | Jobs tab | Done | `found_at, source, company, title, location, remote, type, clearance, url, posted, fit_score, fit_reason, status, notes`. Created on the first write with a frozen header and a status dropdown (New, Applied, Skipped, Interview, Rejected, Offer). Append-only: the agent never changes a Jobs row, so `status` and `notes` are always Art's. |
| 6 | Dedup, age, cap | Done | By normalized URL (no default port, fragment or utm_ tags) and by company+title, against every Jobs row and within the run. Jobs older than `OSIVEX_JOBS_MAX_AGE_DAYS` (14) skipped. At most `OSIVEX_JOBS_DAILY` (15) new rows, best score first, then newest. |
| 7 | Hire-1099 leads | Done | A `subcontractor = true` company with a relevant non-W2 job (1099, contract, C2C or not stated) becomes an Organizations row: track Hire-1099, segment "508 contractor", `To research`, url = the company's own site, `source` = the job URL, the job in `notes`, event `org_added`. Dedup is the org finder's (name or domain against every row, any status). Then the usual path: contact finder (published address only), Writer, Gmail draft. Hire-W2 never gets a draft. |
| 8 | CLI and daily | Done | `run.py --find-jobs [--dry-run] [--limit N]`. `--daily` runs a `jobs` step after `orgs` and before `targets`, so new leads are researched the same day. A failure is reported at the end (exit 1) but targets still run. Workflow: `USAJOBS_API_KEY`, `USAJOBS_EMAIL` secrets and the job variables; `print_github_secrets.py` knows them. |
| 9 | Tests | Done | 937 passed (748 before): parsers on fixture files, config (the agreed boards, no accessiBe / fable), every type and clearance case, scoring, the reason fact check and limits with a fake client, a reason never crediting a skill outside the profile (15 outside skills × 4 phrasings rejected, × 3 gap phrasings allowed), dedup (URL forms, company+title, Art's Applied row untouched), age, cap, leads (subcontractor only, not W2-only, never a known company), dry run writes nothing, the Jobs tab on the fake sheet, the daily step, CLI flags. |
| 10 | Docs | Done | This summary, DECISIONS, LESSONS, README, backlog, CLAUDE.md layout, `.env.example`. |

## 3. Dry runs on the real tracker (2026-12-15)

### First dry run (first profile: 8 short facts)

`python run.py --find-jobs --dry-run`, without a USAJOBS key yet (skipped with a
warning). 59 jobs read from the boards; 55 not relevant, 2 older than 14 days,
2 new:

Both new jobs were W2 roles at one company from the board list: a QA engineer role
(score 95) and a senior QA engineer role (score 75), both remote. The model reasons
named the real matches (Section 508, ANDI, JAWS, VoiceOver, manual QA, remote) and the
gaps the posting asked for.

No Hire-1099 lead: both new jobs are W2, and the two relevant subcontractor jobs (a
508 compliance role and a QA/test role) were older than 14 days. Both model reasons
passed the fact check (2 of 2 kept). (Company names and job titles from the runs stay
in the Jobs tab, not in the repository.)

### Second dry run (full confirmed profile)

The profile grew from 8 short facts to the full confirmed list, with five more
weighted skills. 60 jobs read; same two new jobs:

| Job | Score before → after | What changed in the model reason |
|---|---|---|
| QA engineer (W2, remote) | 95 → 100 | Skills that were in the profile but missing from the short version now count as matches; the gaps left are tools the profile really lacks |
| Senior QA engineer (W2, remote) | 75 → 95 | Same: matches added, only real gaps left |

Selenium, Playwright, SQL and API testing are no longer listed as missing; the gaps
left are real ones (Postman, Tosca, Cypress...). On the way, two checks misfired and
were fixed: a 300-character cap dropped a correct reason (now 400), and "Oracle SQL
Developer" in a gap clause was read as "lacks SQL" (product names are now told apart).

## 4. First real run (2026-12-15)

`python run.py --find-jobs`: "Tracker: created tab Jobs", 2 new jobs in Jobs (the two
above, status New), 0 Hire-1099 leads, exit 0. The rows read back from the sheet, and a
dry run right after found "0 new, 2 already in Jobs": dedup works on the real tab.

### axe-core added to the profile (Art, after the first run)

New fact: "axe-core: automated accessibility testing (built the OSIVEX checker on it
and evaluated it against manual review)", and a skill "automated accessibility testing
(axe-core)" (weight 5). The row already written for the QA engineer job still says
"Axe/pa11y ... none of which appear in the profile": the tab is append-only, so Art
edits that cell by hand if he wants. A reason like that is now rejected (test), and a
fresh model reason for the job names axe-core as a match and only pa11y as a gap.

Still to do (Art): request the USAJOBS key with info@osivex.com, put `USAJOBS_API_KEY`
and `USAJOBS_EMAIL` into `.env` and GitHub Secrets (`print_github_secrets.py`); until
then USAJOBS is skipped with a warning, locally and in Actions.
