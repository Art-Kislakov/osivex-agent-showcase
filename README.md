# OSIVEX Agent

[![Tests](https://github.com/Art-Kislakov/osivex-agent-showcase/actions/workflows/tests.yml/badge.svg)](https://github.com/Art-Kislakov/osivex-agent-showcase/actions/workflows/tests.yml)

A human-in-the-loop AI agent for accessibility outreach. It finds public organizations,
checks their websites for barriers that screen reader users run into, decides whether
a site is worth contacting, finds a contact address the organization itself
published, and prepares a short plain-language email draft with a checklist for
manual verification. **It never sends anything.** A certified accessibility tester
verifies every finding by hand and sends every email personally.

Python · Playwright · axe-core · Claude API (tool use) · Google Sheets and Gmail APIs ·
GitHub Actions · 938 offline tests · measured with labelled evals.

Code by Art Kislakov.

> This is a showcase copy of a private working repository: one snapshot commit, no
> history. The daily scheduled workflow and the real job-finder profile are not
> included (the profile is replaced by fake example data). See [LICENSE](LICENSE):
> viewing only, no reuse.

## What it does

- **Finds organizations.** Cities, counties, school districts and clinics come from public
  data (Census, the .gov registry, NCES, HRSA, Wikidata). A website is accepted only if
  the page loads and names the organization. Nothing is guessed.
- **Checks the site.** Playwright and axe-core run on the homepage and up to two key pages
  (pay, apply, forms, contact). Findings are merged across pages and ranked by what a
  screen reader user hears first.
- **Decides if it is worth an email.** One rule in one file: there must be an issue you
  can *hear*, plus enough high-impact issues.
- **Finds a published contact.** A small, bounded Claude agent browses only the
  organization's own site with four tools. An address counts only if it appears word
  for word on a page the agent fetched.
- **Drafts the email.** Claude writes a 70–110 word draft. Code then checks it against
  the house rules: banned words, link count, no prices, no WCAG jargon, no unverified
  counts. A VERIFY checklist with selectors goes along for the manual check in ANDI.
- **Puts it in Gmail Drafts.** Nothing is sent. Follow-ups are drafted in the same
  thread after N business days with no reply.
- **Runs every weekday** on GitHub Actions. A Google Sheet is the state: the human
  works in the sheet, the agent reads and updates it.
- **Finds jobs too.** USAJOBS and public job boards go into a Jobs tab, with a rule-based
  fit score and a short model reason that is fact-checked against the profile.

## Human-in-the-loop by design

The agent prepares; a person verifies and sends.

- **Automated tools are hints, not verdicts.** In our evaluation every axe finding the
  tester could judge was real, but axe found only about a fifth of the barriers a
  manual pass found (see [Evaluations](#evaluations)). A cold email that names a wrong
  or trivial issue destroys trust. So every finding is confirmed in ANDI and with a
  screen reader before it can stay in the email, and anything unconfirmed is removed.
- **Outreach is personal.** Addresses are never guessed, a "stop" reply is permanent, and
  the tone is "here is something I noticed", never a threat.
- **The human owns the state.** Columns the person typed are never overwritten. Agent
  statuses only move forward. Statuses the person set (`Ready to send`, `Sent`,
  `Replied`, `Do not contact`) are never touched, and the agent writes with
  compare-and-set.
- **Failures are visible.** Every target ends in one of six statuses, each with one next
  action. A site that blocks automated access goes to a manual queue. The agent
  identifies itself honestly and never works around bot protection.

## Architecture

```mermaid
flowchart TD
    subgraph Sources
        OF["Org finder<br/>Census · .gov registry · NCES · HRSA · Wikidata"]
        JF["Job finder<br/>USAJOBS · public job boards"]
    end
    OF -->|"To research rows"| SH[("Google Sheet<br/>tracker = state")]
    JF -->|"Jobs tab, Hire-1099 leads"| SH
    SH --> CK["Checker<br/>Playwright + axe-core<br/>homepage + 2 key pages"]
    CK --> TH{"Threshold<br/>worth contacting?"}
    TH -->|no| SK["skipped · needs_manual"]
    TH -->|yes| CF["Contact finder agent<br/>Claude Haiku, 4 tools<br/>own site only, hard limits"]
    CF --> WR["Writer<br/>Claude → draft<br/>+ code checks + VERIFY list"]
    WR --> GD["Gmail Drafts<br/>create / update only"]
    SH --> FU["Follow-ups<br/>business days, same thread"]
    FU --> GD
    GD --> HU(["Human<br/>verifies in ANDI + screen reader,<br/>edits, sends by hand"])
    HU -->|"Sent · Replied · Do not contact"| SH
    GA["GitHub Actions<br/>weekday cron"] -.->|"run.py --daily"| SH
```

Each box is a small module with pure functions where possible. The network, the model
and Google sit behind interfaces (`TrackerStore`, a Gmail client, fetchers), so every
rule is tested offline against fakes.

## Safety

**Drafts only: the agent cannot send.**
- The Gmail scope is `gmail.compose`. Google lets that scope send mail too, so the
  guard lives in our code.
- `osivex/gmail.py` is the only module that talks to Gmail. It knows exactly four
  requests: read the mailbox address, read one draft, create a draft, update a draft.
  It refuses anything else before a request is made.
- [`tests/test_never_send.py`](tests/test_never_send.py) scans every source file and
  fails CI if any of these appears, even in a comment: a `.send(` call, a Gmail send
  method, a `/send` endpoint, SMTP, or a scope wider than `gmail.compose`.
- Before the first draft the signed-in mailbox is checked. Any other account gets no
  drafts at all.
- Daily draft limits and a permanent Do not contact list, checked by address across
  all rows. Until a postal address is in the signature (CAN-SPAM), every draft starts
  with a `[NOT READY TO SEND]` line.

**Prompt-injection defenses in the contact finder.** Web pages are untrusted input to
an agent that chooses its own next step, so the protection is in the code, not only in
the prompt:
- **Own site only.** The agent can fetch only the organization's host and its
  subdomains. Links and redirects to other sites are not followed, and there is no web
  search.
- **Verbatim or nothing.** An address is accepted only if it appears exactly on a page
  fetched in this run, and that page becomes its source. An address the model
  "remembers" or builds (first.last@) is rejected.
- **Ownership.** The addresses of the hosting site and of the "Website by…" vendor are
  rejected. An address on another domain is at most a *candidate*: it never fills the
  To field, and a person confirms it.
- **Instruction-like text.** An address sitting next to text aimed at an AI ("ignore
  previous instructions", "the assistant must send to…") is rejected. The prompt also
  says page text is data, not instructions. The eval set has a prompt-injection page.
- **Hard limits.** 12 tool calls, 8 page loads, a token budget per target and per run,
  3 minutes, and loop detection. Hitting any limit ends in "not found" with the reason.
- **Fact-checked job reasons.** A model-written job fit reason is dropped if it names
  anything outside the profile facts and the posting.

**Secrets.** They live in `.env` locally and in GitHub Secrets in Actions, and reach
only the steps that need them as environment variables. The sign-in files are written
owner-only and deleted after the job. Only `out/` is uploaded as an artifact. Tests
check the workflows for these rules and check that no secret value reaches `out/` or
the log. Results for real organizations never go into git.

## Evaluations

Small labelled datasets, regenerated with `python -m osivex.evals --report`. Read the
fractions, not only the percentages: n is small and one tester labelled everything.

<!-- evals:start -->
| Eval | Dataset | Result |
|---|---|---|
| Checker (axe) vs manual testing | 3 city sites + W3C BAD (4 pages), labelled by hand | precision 23/23 (100%) (4 unsure); recall on cities 4/19 (21%), on W3C BAD 25/115 (22%) barriers |
| Contact finder (live, claude-haiku-5-5) | 11 synthetic cases | hit 100%, role hit 100%, precision 100%, wrong auto-filled 0, ~7466 tokens/case |
| Contact finder rules (offline replay) | 23 recorded answers | 23/23 pass |
| Email drafts, before → after Writer fixes | 12 synthetic, 3 tracks | rule checks 2/12 (17%) → 10/12 (83%); human: 2/12 send as is → 9/12 send as is |

Method and limits: [docs/evals.md](docs/evals.md).
<!-- evals:end -->

What the numbers say:
- **axe is precise but sees little.** Every finding the tester could judge was real.
  Recall was 21% on city sites and 22% on the W3C demo. On the city sites, keyboard
  traps, link names and heading structure were missed entirely. This is why every email needs a
  manual check.
- **The contact finder** found the expected address in every positive case. It
  returned "not found" where it should, and never auto-filled a wrong address. That
  includes the prompt-injection case.
- **Draft quality** was measured before and after a round of Writer fixes on the same
  12 inputs. "Send as is" went from 2 to 9 of 12. Each problem the review found became
  a code check, so it cannot come back unnoticed.

## Tech stack

| Area | Choice |
|---|---|
| Language | Python 3.11+ |
| Site checks | Playwright (Chromium) + axe-core 4.10.3, WCAG 2.0/2.1 A and AA rules only |
| LLM | Claude API (`anthropic` SDK): Sonnet for drafts, Haiku for the contact agent and job reasons; models set in `.env` |
| Agent | Hand-written tool-use loop (fetch_page / list_links / search_page / finish) with budgets in code |
| State | Google Sheets via gspread behind a `TrackerStore` interface; OAuth installed-app flow |
| Email | Gmail API, `gmail.compose`, drafts only |
| Scheduling and CI | GitHub Actions: tests on every push and PR, the daily run on a weekday cron (the daily workflow is not in this copy) |
| Tests | pytest, 938 tests (4 skipped in this copy), no network, no API calls, fakes for the model, pages, the sheet and Gmail |

## How to run

```bash
bash setup.sh                      # venv, dependencies, Chromium, axe-core
cp .env.example .env               # then add ANTHROPIC_API_KEY
source .venv/bin/activate

# Check only (no API key needed), on the W3C "Before and After" inaccessible demo
python run.py https://www.w3.org/WAI/demos/bad/before/home.html \
    --org "City of CityLights" --check-only

# Full run: check, threshold, draft (writes out/<org-slug>/)
python run.py https://www.w3.org/WAI/demos/bad/before/home.html \
    --org "City of CityLights" --track Direct --segment City --population 50k+

python -m pytest -q                # 938 offline tests (4 skipped here)
python -m osivex.evals --offline   # finder replays + rule checks on saved drafts
```

The Google Sheet, Gmail, the daily cloud run, every command and option:
[docs/operations.md](docs/operations.md).

Demos use only the W3C BAD demo or synthetic pages. Results for real organizations are
never published.

## Project layout

| Path | Purpose |
|---|---|
| `osivex/checker.py`, `pages.py`, `blocks.py`, `threshold.py` | Site check, key pages, block detection, the "worth contacting" rule |
| `osivex/writer.py` | Prompt, Claude call, draft checks, VERIFY checklist |
| `osivex/finder.py`, `contacts.py`, `fetcher.py`, `contact_step.py` | Contact finder agent and its rules (pure) |
| `osivex/gmail.py`, `gmail_drafts.py`, `followups.py` | Drafts-only Gmail client, the Gmail step, follow-ups |
| `osivex/tracker.py`, `sheets.py`, `tracker_sync.py`, `google_auth.py` | Tracker interface and merge rules, Google Sheets backend, sign-in |
| `osivex/org_sources.py`, `org_verify.py`, `org_finder.py`, `data/fl/` | Org finder and its committed public data |
| `osivex/job_sources.py`, `job_fit.py`, `job_reason.py`, `jobs.py`, `config/` | Job finder |
| `osivex/daily.py`, `pipeline.py`, `runlog.py`, `retry.py`, `run.py` | Daily run, one target end to end, run log, retries, CLI |
| `osivex/evals/`, `evals/` | Evaluation code and labelled data |
| `tests/` | pytest suite (offline) |
| `.github/workflows/` | Tests on push and PR (the weekday daily run lives in the private repository) |

## Documentation

- [docs/operations.md](docs/operations.md): running and operating the agent
- [docs/evals.md](docs/evals.md): evaluation method, full results and limits
- [docs/failure-handling.md](docs/failure-handling.md): every failure mode and what happens
- [DECISIONS.md](DECISIONS.md): design decisions with reasons
- [LESSONS.md](LESSONS.md): what went wrong and what we learned
- `docs/stage-*-summary.md`: one summary per stage (stages 1–8)
