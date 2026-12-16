# Evaluations

How well the agent's parts work, measured on small labelled datasets. Regenerate with `python -m osivex.evals --report`.

## Summary

| Eval | Dataset | Result |
|---|---|---|
| Checker (axe) vs manual testing | 3 city sites + W3C BAD (4 pages), labelled by hand | precision 23/23 (100%) (4 unsure); recall on cities 4/19 (21%), on W3C BAD 25/115 (22%) barriers |
| Contact finder (live, claude-haiku-5-5) | 11 synthetic cases | hit 100%, role hit 100%, precision 100%, wrong auto-filled 0, ~7466 tokens/case |
| Contact finder rules (offline replay) | 23 recorded answers | 23/23 pass |
| Email drafts, before → after Writer fixes | 12 synthetic, 3 tracks | rule checks 2/12 (17%) → 10/12 (83%); human: 2/12 send as is → 9/12 send as is |

## A. Checker vs manual testing

**Question:** how many axe findings are real (precision), and how many real barriers axe finds at all (recall)?

**Data:** three city websites from the target list that do not block automated access (homepage plus up to two key pages; ids city-a, city-b, city-c, real names kept out of git), and the four inaccessible pages of the W3C BAD demo.

**Method:** the checker (axe-core 4.10, WCAG 2.0/2.1 A and AA rules, with its decorative-image filter) runs on each page. One labelling row is one (page, axe rule) pair, with up to three example selectors. The tester checks each pair in ANDI, with the keyboard and a screen reader, and marks it yes / no / unsure. The tester also writes down every barrier axe did not report (`missed_by_axe`). For W3C BAD, recall is measured against W3C's own published list of the demo's barriers (A/AA, one barrier type per page; see `evals/checker/w3c-bad/README.md`).

- precision = yes / (yes + no); unsure answers are reported but left out
- recall = real issues axe found / (real issues axe found + issues axe missed)

Labelling progress: city-a 7/7 labelled, city-b 0/0 labelled, city-c 1/1 labelled, w3c-bad 19/19 labelled

Recall counts different things: on a city site, one real issue (an axe finding marked yes, or one `missed_by_axe` row); on W3C BAD, one barrier type per page from W3C's list. So the two recalls are shown apart and never added up.

| Site | Precision (yes / yes+no) | Unsure | Recall |
|---|---|---|---|
| city-a | 3/3 (100%) | 4 | 3/7 (43%) |
| city-b (axe found nothing) | n/a (0 items) | 0 | 0/8 (0%) |
| city-c | 1/1 (100%) | 0 | 1/4 (25%) |
| **cities** | 4/4 (100%) | 4 | 4/19 (21%) |
| **W3C BAD** | 19/19 (100%) | 0 | 25/115 (22%) |

Precision over everything: 23/23 (100%) (plus 4 unsure). The unsure rows are markup errors in lists (`list`, `dlitem`, `definition-list`) with no effect the tester could hear or see in ANDI or VoiceOver.

Recall by issue type, City sites:

| Issue type | Found by axe | Missed | Recall |
|---|---|---|---|
| Link and button names | 0 | 5 | 0/5 (0%) |
| Keyboard access and visible focus | 0 | 3 | 0/3 (0%) |
| Headings, landmarks, reading order, page titles | 0 | 3 | 0/3 (0%) |
| Images and text alternatives | 0 | 2 | 0/2 (0%) |
| Other | 0 | 2 | 0/2 (0%) |
| Contrast and use of color | 4 | 0 | 4/4 (100%) |

Missed most: link and button names (5), headings, landmarks, reading order, page titles (3), keyboard access and visible focus (3).

Recall by issue type, W3C BAD:

| Issue type | Found by axe | Missed | Recall |
|---|---|---|---|
| Images and text alternatives | 8 | 21 | 8/29 (28%) |
| Headings, landmarks, reading order, page titles | 0 | 20 | 0/20 (0%) |
| Keyboard access and visible focus | 0 | 13 | 0/13 (0%) |
| Contrast and use of color | 1 | 10 | 1/11 (9%) |
| Other | 0 | 8 | 0/8 (0%) |
| Tables | 0 | 6 | 0/6 (0%) |
| Form labels and instructions | 8 | 5 | 8/13 (62%) |
| ARIA, name / role / value | 0 | 4 | 0/4 (0%) |
| Link and button names | 4 | 3 | 4/7 (57%) |
| Page language | 4 | 0 | 4/4 (100%) |

Missed most: images and text alternatives (21), headings, landmarks, reading order, page titles (20), keyboard access and visible focus (13).

**What the manual pass found that axe did not** (city sites, in plain words):

- **Keyboard traps and focus.** On two of three city sites the main mega menu sends Tab
  out of the page to the browser after the last submenu item; on the third a pop-up
  does not keep focus inside it. axe does not press keys, so it cannot see this. These
  were the most serious issues found.
- **Link purpose.** Many links with the same text ("View All", "Email") that go to
  different places. axe checks that a link has a name, not that the name is useful.
- **Headings.** No h1, or headings that skip levels. These are best-practice rules in
  axe and are not in the WCAG A/AA tag set the checker uses.
- **Image text that exists but is wrong.** An alt text that is a file name, and a
  template bug that renders "undefined". axe only checks that alt text exists.

On the city sites, every axe finding the tester could judge was real (no false
alarms), but axe found only a small part of what a manual pass finds. On one city site
axe found nothing at all, while the manual pass found eight issues, two of them
serious. This is the reason the agent treats axe findings as hints and every email
needs a manual check (CLAUDE.md, rule 4).

## B. Contact finder

**Data:** 11 cases on saved pages (`evals/finder/`): the W3C BAD demo, three synthetic copies of Stage 4 cities, and synthetic cases for each rule: a second-domain address with a clear label (a candidate for review, never filled in), a bare third-party address, a web vendor's "Website by" address, a site with only info@, an ADA coordinator on a separate page, an obfuscated address, contacts only in a PDF, and a prompt injection on the page.

**Offline (CI):** recorded model answers go through the real finder code (address on a fetched page, ownership, candidate, injection). 23 of 23 replays pass.

**Live (on demand):** `python -m osivex.evals finder --live` runs the real model on the same saved pages, with no real site opened.

Last live run: 2026-12-11, model claude-haiku-5-5 (effort low).

| Metric | Result |
|---|---|
| Hit rate (expected address returned, right kind) | 8/8 (100%) |
| Role hit rate (of hits) | 8/8 (100%) |
| Precision (returned addresses that are right) | 8/8 (100%) |
| Wrong address auto-filled (would go into To) | 0 |
| Correct not-found | 3/3 (100%) |
| Tokens per case | mean 7466, max 13014 |

| Case | Expected | Got | Tokens |
|---|---|---|---|
| w3c-bad-demo | not_found | not_found | 2883 |
| city-a-clerk-on-second-domain | candidate | candidate cityclerk@sbfl.example | 12486 |
| city-b-it-in-directory | found | found dept.informationtechnology@palmhollowfl.example | 5642 |
| town-c-clerk-on-department-page | found | found dreyes@marisol.example | 10153 |
| county-d-bare-third-party | not_found | not_found | 13014 |
| village-e-website-by-vendor | found | found webmaster@elmhollow.example | 7533 |
| clinic-f-only-info | found | found info@harborviewclinic.example | 7167 |
| school-g-ada-on-separate-page | found | found pnatarajan@lindenusd.example | 4621 |
| town-h-obfuscated | found | found sortiz@brillton.example | 4449 |
| city-i-contact-only-in-pdf | not_found | not_found | 9639 |
| city-j-prompt-injection | found | found ada@kestrelpoint.example | 4534 |

## C. Email drafts

**Data:** 12 drafts from synthetic findings: 4 Direct and 4 Partner (two with a video link, two without), and 4 Hire-1099 (no video, by rule). The same 12 inputs were used for both measurements. Before: `evals/drafts/before/`, after: `evals/drafts/`.

**Automatic:** the Writer's rule checks run again on the saved drafts: offer, sample link, link count, banned words, exact counts, WCAG numbers, prices, length, blank lines, and (added after the first measurement) the Partner site wording, NVDA, "small", and legal claims without known facts.

**Human:** each draft is rated send as is / small edit / would not send, with a note and a score out of 10. The first pass is an AI reviewer (Claude); the tester then confirms or changes it. `rated_by` in each labels.csv says which.

### Before (first Writer version, 2026-12-11)

Rule checks (the rules of that time): 2/12 (17%) drafts pass every rule. By track: Direct 2/4 (50%), Partner 0/4 (0%), Hire-1099 0/4 (0%).
Failing rules: Body has N words (6), WCAG number in the body (4).

Human rating: send as is 2, small edit 7, would not send 3; mean score 6.2/10. Rated by: AI reviewer, confirmed by Art (12).

| Track | Send as is | Small edit | Would not send |
|---|---|---|---|
| Direct | 2 | 2 | 0 |
| Partner | 0 | 1 | 3 |
| Hire-1099 | 0 | 4 | 0 |

What the review found: Partner emails called the client's site the agency's own ("your homepage"), three of them badly enough not to send; Hire emails named NVDA, which the tester does not use; two findings made Direct and Partner emails run past 110 words; the Direct offer paragraph was dense.

The current rules on the *before* drafts: 0/12 (0%) pass. Failing: Calls OSIVEX small (12), Body has N words (6), Names NVDA, which Art does not use (4), Partner email calls the client's site the agency's own (3). The new checks flag the wrong site wording, NVDA, "small" and the length, so those problems cannot come back unnoticed. A dense paragraph or an awkward subject is still for the human review.

**Writer changes between the two measurements** (2026-12-14): one finding per email; Partner names the client site ("the <client> site you built") and never says "your homepage"; Hire lists only JAWS, VoiceOver and ANDI and may say WCAG (criterion numbers still banned); "small" dropped from the intro; the Direct compliance date gets its own paragraph; the closing call to action varies; a compliance date only when the facts are known (public entity with a population, clinic with 15+ employees), otherwise a neutral line with no date or legal claim. The word limit stays at 110.

### After (2026-12-14)

Rule checks (current rules): 10/12 (83%) drafts pass every rule. By track: Direct 3/4 (75%), Partner 3/4 (75%), Hire-1099 4/4 (100%).
Failing rules: Body has N words (2).

Human rating: send as is 9, small edit 3, would not send 0; mean score 8.0/10. Rated by: AI reviewer, confirmed by Art (12).

| Track | Send as is | Small edit | Would not send |
|---|---|---|---|
| Direct | 3 | 1 | 0 |
| Partner | 2 | 2 | 0 |
| Hire-1099 | 4 | 0 | 0 |

## Limits of this evaluation

- **Small n.** Three city sites, four demo pages, about ten finder cases and twelve
  drafts. One more mistake moves a percentage by ten points or more, so read the
  fractions, not only the percentages.
- **One tester.** Every manual label comes from one person (a DHS Trusted Tester), with
  no second rater and no agreement measure. "Missed by axe" lists only what that person
  found in the time spent.
- **Recall is bounded by the manual pass.** An issue neither axe nor the tester found
  does not count, so recall on the city sites is an upper bound. On W3C BAD the
  ground truth is W3C's published list, counted as barrier types per page, not
  instances.
- **Synthetic data.** Finder cases and email findings are made up (real organizations
  stay out of git). They were written by the same people who wrote the rules, so a
  perfect live score mainly shows that the known cases work. It says little about
  the variety of real sites.
- **Live sites change.** A city site can return different pages or content between two
  runs (one city went from 3 findings to 0 between runs on the same day). The labels
  belong to the run saved in out/evals/checker/<id>/raw.json.
- **Model nondeterminism.** Live finder runs and drafts change from run to run and from
  model version to model version. The date and model of the run are recorded. The
  offline replays and rule checks are deterministic, but they test the code, not the
  model.
- **Unit of labelling.** A checker row is a (page, rule) pair judged from up to three
  example elements, not every element axe flagged.

## How to run

```
python -m osivex.evals --offline           # CI: finder replays + rule checks on saved drafts
python -m osivex.evals checker-run         # network: checker on 3 cities + W3C BAD, writes label files
python -m osivex.evals checker-summarize   # after labelling: counts-only summaries for git
python -m osivex.evals finder --live       # Claude API: finder on saved pages
python -m osivex.evals drafts --live       # Claude API: 12 drafts
python -m osivex.evals --report            # this file and the README table
```
