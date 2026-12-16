# Backlog

Items found while running real batches. Each one names the stage it is planned for.

## From Stage 7 (job finder, 2026-12-15)

- **USAJOBS key:** Art requests it (info@osivex.com) and adds `USAJOBS_API_KEY`,
  `USAJOBS_EMAIL` to `.env` and GitHub Secrets; then a dry run with USAJOBS and the
  first real `--find-jobs`.
- **Tune the profile after a week of rows:** the weights, `min_score` and the relevance
  patterns in `config/profile.toml` are a first guess. Look at what Art marks Skipped.
- **Age limit:** the only real 508 role found (a 508 compliance role at a subcontractor) was
  25 days old on the first run. If good roles stay open longer, raise
  `OSIVEX_JOBS_MAX_AGE_DAYS`.
- **More public boards:** check each new accessibility / federal digital-services
  company for a Greenhouse, Ashby or Lever board (Lever's docs allow third-party reads
  of published postings) and add it to `config/job_sources.toml`, after Art approves.
- **Closed jobs:** rows stay when a posting is taken down. A later step could mark the
  `notes` of a New row "posting gone" (append-only today, so not done).
- **Hire-1099 lead with a job reference in the draft:** the Writer does not mention the
  posting yet; the job is in the row's `notes` for Art.

## From Stage 6 (org finder, 2026-12-14)

- **cms / overlay for rows added by hand and for checked targets:** the checker loads
  the homepage anyway; record `cms` and `overlay` there too (fill only when empty), and
  use the CivicPlus note in the VERIFY checklist ("check mega-menu keyboard").
- **Mention the platform in outreach** (backlog idea from the manual review): only once
  Art has confirmed the CivicPlus mega-menu defect on that site in ANDI.
- **Slow sites:** the first dry run had one city time out (45 s). If many big cities end
  in needs_manual for timeouts, try one retry with a longer timeout. Timeouts only:
  blocked sites (Cloudflare, Access Denied, Incapsula) are reviewed by hand, always;
  nothing in the finder ever tests or works around bot protection (hard rule above).
- **More segments for the finder:** special districts and housing authorities (.gov
  registry "Special district" type), counties' constitutional officers are excluded on
  purpose.
- **HRSA grantees that are not clinics** (a university, a hospital district) are added
  as `Clinic`; consider filtering by "Grantee Organization Type" after Art reviews the
  first clinic rows.
- **Population of special school districts** (lab schools, FL Virtual) is unknown; they
  are left out (only the 67 county districts are candidates).
- **Yearly refresh reminder:** Census publishes city estimates in May, NCES the LEA
  directory in summer. A scheduled `--refresh-sources` that opens a PR could replace the
  manual step.

## From the first cloud run (2026-12-10)

- [x] **Finder accepted a third-party feedback address** (W3C BAD demo,
  `wai-site-comments@w3.org`). Done in Stage 5b: `contacts.ownership_problem`, a prompt
  line, and the W3C BAD demo as the first finder eval case (expected not found).
- [x] **Mark test / demo targets so `--daily` never touches them.** Done in Stage 5b:
  status `Test` plus a guard on `w3.org/WAI/demos/` URLs.
- **Run the finder eval live several times** (`python -m osivex.finder_eval --live`):
  one live run passed 4 of 4 (Stage 5b summary); the model is not deterministic, so
  repeat it (e.g. 5 runs) before trusting a prompt change, and report the pass rate.
- **More finder eval cases from real runs:** each time Art marks a found address as
  wrong (or a miss as wrong), save the pages (synthetic copy if it is a real
  organization) and add a case.

## Later (found in Stage 5)

- **Confirm threading on the first real follow-up.** Check in Gmail (and, if possible,
  in the recipient's client) that the follow-up sits under the first email. If Gmail
  replaced our Message-ID on sending, In-Reply-To points nowhere for the recipient;
  then consider `gmail.readonly`-free alternatives or accept Gmail-side threading only.
- **US federal holidays** in the business-day count (Thanksgiving, Christmas): today
  only weekends are skipped, so a follow-up can be drafted on a holiday.
- **Raise the Gmail limit by date** (rule 3: 5–10 the first two weeks, then 15, then
  20) automatically from the date of the first real send, instead of Art editing the
  Variable.
- **Findings of `Needs video` rows live only in the 7-day artifact.** Art needs them to
  record the clip. Write the top findings (page + plain-language issue) into the
  tracker reason or a `findings` column so they outlive the artifact.
- **Contact search retries in the cloud.** `--daily` searches a drafted row once; a
  miss is retried only by `--find-contacts` on the Mac. Consider one retry after N days.
- **`--gmail-pending` in the cloud** cannot work (it reads `out/`). `--daily` avoids
  deferring new drafts, but a Gmail failure mid-run leaves a `Drafted` row without a
  Gmail draft: today that needs a re-run on the Mac (`--regen` or `--gmail-pending`).
- **A run summary e-mail or sheet tab** ("Daily log") so Art sees each run's summary
  without opening Actions.

## Later (found in Stage 3)

- Direct email layout (Art, after the Gmail check): the third paragraph is too dense.
  Split it into two: the ADA compliance date on its own, then "who I am + the free
  3-page offer + sample link". Same length (70-110 words); update the Direct template,
  the style example and the review tests.
- ~~Do-not-contact list (rule 6)~~ — done in Stage 5: status `Do not contact`, set by
  Art, checked by address across all rows.
- ~~Per-mailbox limits per day (rule 3)~~ — done in Stage 5: per New York day, counted
  from the Events tab, first emails and follow-ups together.
- ~~Rows where Art added a video link~~ — done in Stage 5: `--daily` re-runs
  `Needs video` rows once the `video` column has a link.

## Later (found in Stage 2)

- ~~`run.py --from-sheet`~~ — done in Stage 5 as part of `--daily`.
- Tracker column for the axe-vs-ANDI match. (The source of an address is now
  `email_source`, Stage 3.)
- Personal Gmail (Hire-W2): decided in Stage 3 — W2 emails are written by hand, never
  a Gmail draft from the agent.
- ~~Token on GitHub Actions~~ — Stage 5: the token from the Mac, as a repository
  secret (`scripts/print_github_secrets.py`).

## Stage 1c

### 1. Accept numbers, warn on invalid population / employees values

**Problem.** `Target.validate()` accepts only `50k+` / `under-50k` for `population` and
`15+` / `under-15` for `employees`. A raw number in targets.csv (for example `80380`,
which is what people naturally type) rejects the **whole row**: the target is lost
because of an optional field. In single-target mode the writer would raise the same error.

**Expected (agreed with Art).**
- A plain number is accepted and converted deterministically: population >= 50,000 ->
  `50k+`, otherwise `under-50k`; employees >= 15 -> `15+`, otherwise `under-15`. The
  conversion is logged, so it is visible, not silent.
- Any other value is not guessed: a clear warning names the value and the accepted ones,
  the value is treated as unknown, the run continues, and the VERIFY checklist gets an
  item so the draft is not sent without a look.

### 2. `needs_manual` status and a manual review queue for blocked sites

**Problem.** Some official sites block automated access (HTTP 403, bot protection,
captcha pages). During the first real batch, `curl` got 403 from two of the
five city sites. Today such a target is either reported as a generic error or,
worse, a block page could be scanned as if it were the real site.

**Evidence from the 2026-12-07 batch (5 Florida cities; names stay in out/, not in git).** Playwright did not
raise an error on blocked pages: the block page loaded with no error and axe scanned it as
if it were the site.
- City A: the homepage was an "Access Denied" page (title `Access Denied`,
  `<html>` with no `lang`). axe reported `html-has-lang` *for the block page*, no key pages
  were found, and the verdict was "No high-impact issues found". The site was never
  actually checked.
- City B: the homepage loaded, but both key pages were Cloudflare challenges
  (title `Attention Required! | Cloudflare`) and were counted as clean pages.

So detection must look at more than the HTTP status: the page title (`Access Denied`,
`Attention Required! | Cloudflare`, `Just a moment...`) and known challenge markers too,
and it must apply to every page, not only the homepage. A target whose homepage is blocked
is `needs_manual`. A target whose key pages are blocked must not count those pages as
"checked, 0 issues": it gets a note with the blocked URLs, or becomes `needs_manual`.

**Expected.**
- The checker detects a block (403/429 status, known bot-protection or captcha pages) and
  gives the target the status `needs_manual` with a short reason (e.g. `HTTP 403`,
  `captcha page`).
- Such a target gets no draft.
- Every `needs_manual` target is appended to `out/manual-queue.csv` with the columns
  `org, url, reason, date`, so Art can review it by hand with ANDI.
- `out/` stays git-ignored (it holds real organizations' data).

**Hard rule.** Never try to bypass bot protection: no user-agent spoofing to get past a
block, no stealth plugins, no captcha solving, no proxies or retries designed to evade it.
A blocked site is a manual-review site.

### 3. De-duplicate key pages by final URL

**Problem.** On city C (a CivicPlus site) two different homepage links (`/m/directory` and
`/directory.aspx`) redirect to the same page, which was then scanned twice and counted as
two of the three pages. The same pattern (`/m/...` mobile URLs) is typical for
CivicPlus/CivicEngage sites, which many cities use.

**Expected.** After navigation, a key page whose final URL was already checked is dropped
and the next candidate is taken, so `--max-pages 3` really means three distinct pages.

## Contact finder (from the first Stage 4 run, 2026-12-09)

- **Finder eval.** Started in Stage 5b (`evals/finder/`, four cases: the W3C BAD
  demo, expected not found, and three cities). Still to do: grow it from Art's yes/no
  per address and role, and report role precision and tokens per target in `--live`.
- **Save per-page address lists in contact.json** so a reviewer can see what else was
  on the pages the finder read (only the chosen address is stored now).

## Ideas from the manual review (2026-12-13/14)

- [x] **Platform detection.** Done in Stage 6 for rows the org finder adds (`cms`
  column; CivicPlus rows get "check mega-menu keyboard" in notes). Rows added by hand
  are not detected yet (see "From Stage 6"). Original note: Two of three reviewed cities run on CivicPlus; both share the same mega-menu keyboard defect (after the last submenu item, Tab leaves the page). Detect the CMS (e.g. `/m/directory`, `DocumentCenter`, CivicPlus markers) and store it in the tracker, so a known platform defect can be checked manually and mentioned in outreach.
- [x] **Overlay detection.** Done in Stage 6 for rows the org finder adds (`overlay`
  column). Original note: One city uses an accessibility overlay widget (AudioEye). Detect common overlay scripts and store `overlay` in the tracker; an overlay does not fix underlying code, which is a useful, neutral talking point.
