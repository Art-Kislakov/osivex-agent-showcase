# Stage 1b — Summary (key pages, threshold, output files, batch mode)

Branch `stage-1b-key-pages`. No email was sent: the agent only prepares drafts.

## 1. What changed

| # | Task | Status | Notes |
|---|---|---|---|
| 1 | Key pages | Done | `osivex/pages.py` picks up to 2 same-site links from the homepage by keywords in the link text and URL (pay, bill, apply, enroll, appointment, forms, permit, patient portal, contact, services...). Skips external links, files (PDF etc.), `mailto:`/`tel:`/`javascript:`, login pages and duplicates. If the homepage lives in a sub-folder, only pages inside it are considered. Image links without text use the image's `alt`. `--max-pages` (default 3, including the homepage). |
| 1a | Findings per page | Done | Violations from all pages are merged per rule: one problem is never listed twice. The same element repeated on several pages (same selector and HTML: a header or footer) is counted once, with the other pages in `also_on`. Every example and every finding records its `page`. A failed key page is logged and does not stop the check; a failed homepage fails the target. |
| 1b | Writer knows the page | Done | The prompt gets `found_on_homepage` and the page title per finding (no URLs). The model may say "your homepage" only for homepage findings. The Direct subject says "website" instead of "homepage" when a finding in the email comes from a key page. The VERIFY checklist shows the page URL. |
| 2 | Threshold | Done | `osivex/threshold.py`, all tuning at the top of the file. Worth contacting = at least one high-impact issue a screen reader user **hears** (unnamed links, unlabeled fields / buttons / dropdowns, image buttons, missing alt on meaningful images) **and** either 2+ distinct high-impact rule types or 10+ high-impact occurrences, counted after merging pages. Contrast counts towards the totals but never qualifies a site on its own. Verdict and reason are printed and saved. Below the threshold no draft is generated. |
| 3 | Output files | Done | `out/<org-slug>/findings.json` (run metadata, per-page status, all ranked rules, verdict, top findings), `draft.txt`, `verify.csv` (`page, issue, selector, axe_rule, confirmed_in_andi, notes`). A `verify.csv` that already has manual input is never overwritten: new rows go to `verify-<date>.csv`. |
| 4 | Batch mode | Done | `--targets targets.csv` (`org, url, track, segment, population, employees, contact`; optional `video`, `built_for`). Rows that fail validation or crash are reported and skipped; a summary is printed at the end. Works with `--check-only` and `--max-pages`. `targets.csv` is git-ignored; `targets.example.csv` uses only the W3C BAD demo. |
| 5 | Tests | Done | New: `test_pages.py`, `test_threshold.py`, `test_output.py`, `test_batch.py`, plus merge tests in `test_checker.py` and page tests in `test_writer.py`. |
| 6 | Docs | Done | This file, DECISIONS.md, LESSONS.md, BRIEF.md status, CLAUDE.md layout, README.md rewritten for recruiters. |

## 2. Tests

pytest: **93 passed, 0 failed** (52 from Stage 1 + 41 new). No network, no API calls.

## 3. Real run on W3C BAD

`python run.py --targets targets.example.csv --check-only`:

- Key pages found: `survey.html` (a form) and `tickets.html`.
- Top 3: unnamed links x7 (homepage), unlabeled form fields x11 (survey page), unnamed dropdowns x3.
- Verdict: WORTH CONTACTING — 5 high-impact rule types, 40 occurrences.
- The broken example row (no URL) was reported and skipped; the batch continued.

Full draft (`--org "City of CityLights" --segment City --population 50k+`), all code checks passed:

```
SUBJECT: A quick accessibility note on the City of CityLights website

Hello,

I run OSIVEX, a small accessibility testing firm in Boca Raton. On your homepage, several navigation links are announced only as "link," so a blind resident can't tell where they lead. On your survey page, some form fields have no label, so users hear an empty "edit text" and must guess.

The DOJ's ADA Title II web rule has a compliance date of April 26, 2027 for public entities serving 50,000 or more people. As a DHS-certified Trusted Tester with Section 508 testing experience on federal government projects, I can check 3 key pages for free and send a short written summary. Sample: https://osivex.com/sample

Would that be useful?
```

`verify.csv`:

```
page,issue,selector,axe_rule,confirmed_in_andi,notes
https://www.w3.org/WAI/demos/bad/before/home.html,Links must have discernible text,"#home > a[onfocus=""blur();""]",link-name,,
https://www.w3.org/WAI/demos/bad/before/survey.html,Form elements must have labels,"input[value=""1""]",label,,
https://www.w3.org/WAI/demos/bad/before/home.html,Select element must have an accessible name,select,select-name,,
```

## 4. To check or decide

- [ ] **5 drafts for real targets, verified in ANDI** (Art): fill `targets.csv`, run the batch, fill `confirmed_in_andi` in each `verify.csv`.
- [ ] **Threshold tuning:** after the first real batch, check whether 2 types / 10 occurrences skips too many or too few sites.
- [ ] **Keyword list:** real city and clinic sites may use words we have not seen yet (e.g. "e-services", "online payments" via a third-party vendor on another domain, which we skip on purpose).
- [x] Carried over from Stage 1: the `osivex.com/audits` redirect is set up.
- [ ] Carried over from Stage 1: the postal address in the signature, before the first real send.
- [ ] Not in this stage: OSIVEX differentiators in the prompt per Track (listed in BRIEF.md under Stage 1b).

## 5. Changed files

- osivex/pages.py (new)
- osivex/threshold.py (new)
- osivex/output.py (new)
- osivex/pipeline.py (new)
- osivex/checker.py
- osivex/writer.py
- run.py
- targets.example.csv (new)
- .gitignore
- tests/test_pages.py, tests/test_threshold.py, tests/test_output.py, tests/test_batch.py (new)
- tests/test_checker.py, tests/test_writer.py
- README.md, BRIEF.md, CLAUDE.md, DECISIONS.md, LESSONS.md
- docs/stage-1b-summary.md (new)
