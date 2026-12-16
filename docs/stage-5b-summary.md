# Stage 5b — Summary (fixes after the first cloud run)

Branch `backlog-first-cloud-run`. No email was sent. The first scheduled `--daily` run
showed two problems: the contact finder accepted the W3C site's own feedback address
for the W3C BAD demo's fictional city, and the demo row (used for testing) was
processed like a real organization. Both are fixed, with a finder eval set to keep the
first one from coming back. The GitHub actions were updated to clear the Node.js 20
warning.

## 1. What changed

| # | Task | Status | Notes |
|---|---|---|---|
| 1 | `Test` status | Done | New value in the status dropdown (applied by the sheet on the next run), human-owned. `--daily` does not take it as a new target or search its contact; follow-ups skip it; the Gmail step never drafts for it. A run by hand still checks, drafts and searches, writing `out/`. |
| 2 | Demo guard | Done | Any row whose URL is on `w3.org/WAI/demos/` is treated as `Test`, with or without the status (`tracker.off_limits`). The daily summary line counts "test / demo row(s) left alone". |
| 3 | Finder: whose address | Done | `contacts.ownership_problem`, called by `verify_result` when the finder passes the organization. Own domains: the homepage host if the homepage is at the root of the host or the host carries a word of the organization's name. Another domain: accepted only when the organization's own page has its name or a role / department word next to the address (or a role in the address, `cityclerk@`); "Website by / Powered by" before it → rejected; on somebody else's site, that site's own addresses → rejected. Accepted other-domain addresses are still flagged for VERIFY. |
| 4 | Finder prompt | Done | One rule: on a demo or someone else's site, that site's addresses are not this organization's contact; finish not_found. |
| 5 | Finder eval set | Done | `evals/finder/cases.json` + saved pages, `osivex/finder_eval.py`. Case 1: W3C BAD demo, expected not found, with four recorded answers (the cloud run's `wai-site-comments@w3.org`, the footer address, a press address claimed as communications, and the Stage 4 not found). Cases 2–4: synthetic copies of the three Stage 4 cities (clerk on a second domain; IT in a staff directory behind a redirect; clerk on a department page reached through the directory, and a general address sent back to the clerk). |
| 6 | Node.js 24 actions | Done | checkout v7, setup-python v7, cache v6, upload-artifact v7, checked in each action's `action.yml` (`node24`). |
| 7 | Tests | Done | 568 passed (530 before), also with `CI=true GITHUB_ACTIONS=true`. |
| 8 | Docs | Done | README (contact finder, finder eval, test rows, tests), DECISIONS, LESSONS, `docs/failure-handling.md`, `docs/backlog.md`, CLAUDE.md layout. |

## 2. Checks

- **The eval catches the bug.** With `ownership_problem` switched off, the replay
  fails exactly where it should: the three W3C answers and the site builder's
  address come back as found.
- **The three cities still work.** All their recorded searches end with the same
  address and role as in Stage 4, including the clerk on a second domain.
- **Live model, saved pages** (`python -m osivex.finder_eval --live`, Haiku, one run):
  4 of 4. W3C BAD: not found after 1 step ("a W3C WAI demonstration page, not the
  city's site"); city A `cityclerk@…` 7 steps; city B IT 3 steps; town C clerk 5 steps;
  about 35 000 tokens in total. One run is not a pass rate: repeat before trusting a
  prompt change (backlog).

## 3. For Art

- **Gmail:** if the cloud run made a draft to `wai-site-comments@w3.org` for "City of
  CityLights", delete it in Gmail Drafts.
- **Sheet:** set that row to `Test` (the value appears in the dropdown after the next
  run opens the sheet; typing it works already). The URL guard protects it anyway.
- **Trade-off to know:** an address on a second domain with nothing around it (a bare
  link in a list) is now rejected as "no contact found"; type it in by hand if you
  know it is right.
