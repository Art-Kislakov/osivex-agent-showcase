# Stage 6 — Summary (organization finder)

Branch `stage-6-org-finder`. No email was sent and nothing was written to the real
tracker: the only run on Art's sheet was `--find-orgs --dry-run`, which opens the
sheet read-only. The agent can now add new Florida organizations to the tracker
itself (status `To research`), so the daily run has work without a hand-built
`targets.csv`.

## 1. What changed

| # | Task | Status | Notes |
|---|---|---|---|
| 1 | Sources | Done | Census Vintage 2025 (cities, counties, population, each city's county), the CISA .gov registry, NCES CCD LEA directory 2024-25 (school district websites), HRSA health center sites (clinic websites), Wikidata P856 (official website, a candidate only). Terms checked and approved by Art before use: federal data in the public domain, Wikidata CC0. `osivex/org_sources.py` |
| 2 | Snapshot | Done | `data/fl/`: 411 cities, 67 counties, 67 school districts, 54 health centers, 440 Wikidata sites, 426 .gov domains (88 KB) with `SOURCES.md`. `run.py --refresh-sources` downloads everything again and writes nothing unless every source parsed. The .gov registry is fetched at every run, with the copy as fallback. |
| 3 | Verification | Done | `osivex/org_verify.py`. A source URL is accepted only if the page loads (honest User-Agent, a fresh tab per site), is not a block page (`blocks.detect_block`), does not redirect to another non-.gov domain, and names the organization (title, site name, h1, header, logo alt). Cities need a type word too unless the domain is theirs in the .gov registry; another city's longer name does not count ("West Palm Beach" is not the Town of Palm Beach). Otherwise `needs_manual` with the reason. |
| 4 | Segment and facts | Done | Cities: Census population, bucketed `50k+` / `under-50k` (drives the ADA date). Counties: their population. School districts: the county's population (Florida districts are county-wide). Clinics: no population and no employees (no source has them): the Writer uses its neutral line. |
| 5 | Dedup | Done | By normalized name (`City of Harbor Point` = `Harbor Point`) or any source domain, against every row whatever its status: Closed, Do not contact, Test, needs_manual are never added again. Also after a redirect, and within one run. |
| 6 | Cap and priority | Done | `OSIVEX_ORG_FINDER_DAILY` (10) new To research rows, `OSIVEX_ORG_FINDER_MAX_CHECKS` (30) candidates verified. Order (Art): Palm Beach, Broward, Miami-Dade first, inside it 50k+ cities, smaller cities, counties, school districts, clinics, by population; then the rest of Florida. `OSIVEX_ORG_REGION` / `--region`: `south-fl` (default), `south-fl-only`, `statewide`. |
| 7 | Platform and overlay | Done | Tracker columns `cms`, `overlay`, `source`, `verified` added at the end of the sheet (filled only when empty). CivicPlus, Granicus, Revize, Finalsite, Apptegy, Edlio, Blackboard, Drupal, WordPress, Squarespace, Wix; AudioEye, UserWay, accessiBe, EqualWeb, Recite Me, Eye-Able, Equally AI. A new CivicPlus row gets "check mega-menu keyboard" in `notes`. |
| 8 | CLI and daily | Done | `run.py --find-orgs [--dry-run] [--limit N] [--region R]`; `--daily` runs an `orgs` step after contacts, and the new To research rows are researched in the same run. A dry run opens the sheet read-only (`SheetsStore(read_only=True)`: not even header columns are added) and writes only `out/org-finder.csv`. Workflow variables added. |
| 9 | Tests | Done | 744 passed (669 before): parsers on fixture files, the committed snapshot, refresh all-or-nothing, verification pass / fail (name, type word, longer name, block, load error, HTTP error, redirects, no URL), cms / overlay, dedup (the five cities already in the tracker, every status, by domain, after a redirect), priority, region, cap, check limit, tracker rows and events, the daily step (same-run research, failure does not stop targets, off), CLI flags, the read-only sheet, widening a full sheet grid before new columns. |
| 10 | Docs | Done | This summary, DECISIONS, LESSONS, README, failure handling, backlog, CLAUDE.md layout. |

## 2. Dry run on the real tracker (2026-12-14)

`python run.py --find-orgs --dry-run`: 599 candidates, 7 tracker rows, about 1.5
minutes. Dedup check on the same sheet: exactly the five cities already in the tracker
are recognized as known.

The dry run listed ten 50k+ South Florida cities (Palm Beach, Broward and Miami-Dade
counties), largest first, with their population, county, source URL and platform:

| Source of the URL | Cities | Platform / overlay seen |
|---|---|---|
| .gov registry | 6 | Granicus (4, one with UserWay), CivicPlus with AudioEye (1), none detected (1) |
| Wikidata P856 | 4 | CivicPlus (3, each with AudioEye or UserWay), Granicus (1) |

Two more went to `needs_manual`: one site timed out after 45 s, one was behind a
Cloudflare challenge. (Real organization names are kept out of the repository: the
list lives in the tracker.)

The first dry run had three more needs_manual rows: one site's late redirect
interrupted the next site's load in the shared browser tab. Fixed with a fresh tab
per site; see LESSONS.

## 3. First real run (2026-12-15)

Art confirmed the list. The first `python run.py --find-orgs` stopped before writing
anything: "Sheets API error 400". The Organizations grid was exactly 30 columns wide
and the four new header cells fell in columns 31–34; the API rejects a write past the
grid. `SheetsStore.load()` now widens the grid (`appendDimension`) before writing new
header columns, and the test fake sheet enforces the grid width like the real API
(see LESSONS).

The second run wrote exactly the ten rows above (`To research`, population `50k+`,
`cms` / `overlay` / `source` / `verified` filled, "check mega-menu keyboard" in the
notes of the CivicPlus sites), plus the two `needs_manual` rows, and 12
events (`org_added`, `org_needs_manual`). Read back from the sheet: 19 rows.

A dry run right after it skipped all 14 known rows (none of the new 12 came back) and
lists the next batch of ten cities. Seven more would go to needs_manual: four "Access
Denied" pages, one Incapsula challenge, one invalid certificate date, and one city
whose only .gov registry domain belongs to its police department and does not
resolve.

## 4. For Art

- **The next ten** are added by the next `--daily` (10 per run) or by
  `python run.py --find-orgs`.
- **New sheet columns** `cms`, `overlay`, `source`, `verified` are at the end of the
  Organizations tab (added on the first real run).
- **needs_manual rows** from the finder: open the URL in a browser; if it is right, set
  the status to `To research` (fix the url first if needed). The finder never checks
  them again.
- **Refresh sources** once a year (Census publishes in May, NCES in summer):
  `python run.py --refresh-sources`, look at `git diff --stat data/fl`, commit.
- To turn the step off in the cloud: repository Variable `OSIVEX_ORG_FINDER_DAILY=0`.
