# Stage 1 — Summary (Checker + Writer v0.2)

Branch `stage-1-writer-v2`. No email was sent: the agent only prepares drafts.

## 1. What changed

### Main task (items 1–11)

| # | Task | Status | Notes |
|---|---|---|---|
| 1 | Checker ranking | Done | Decorative images (borders, spacers, divider lines, repeated small gifs) are no longer counted or used as examples. On W3C BAD, 24 of 33 images were filtered out. Unnamed links come first, then fields, buttons and dropdowns without labels, then contrast. |
| 2 | Three templates per Track | Done, slightly broader | Direct, Partner, Hire. Hire is split into two variants: Hire-1099 (from OSIVEX, offering to work on a project) and Hire-W2 (a personal email from the personal Gmail with a personal signature without OSIVEX — confirmed). Hire-C2C is disabled in code until the LLC is registered. Hire emails have no site findings and no video. |
| 3 | First-person tone, no WCAG numbers or jargon | Done | The email opens with "I run OSIVEX, a small accessibility testing firm in Boca Raton", and the qualification is a single sentence. The model receives a description of what a screen reader user hears instead of rule names. WCAG numbers appear only in the VERIFY checklist. |
| 4 | `--population` parameter | Done, with an addition | 50k+ → April 26, 2027, under-50k → April 26, 2028, always with the words "compliance date". Addition: without the parameter the email has no date (no date is better than a wrong one), and the checklist gets a reminder. |
| 5 | Links: one in the body + video, audits page only in the signature | Done | `osivex.com/sample` and `osivex.com/audits` moved to `.env` and `.env.example`. The code counts links in every draft. **`/audits` currently returns a 404** (see section 4). |
| 6 | Signature | Done | "Art Kislakov, DHS-Certified Trusted Tester", then OSIVEX, the audits page, Boca Raton, and the "stop" line. The postal address is still a TODO and is required before the first real send. |
| 7 | Plain text, 70–110 words | Done | The code checks the length of every draft. The new draft is 105 words. |
| 8 | pytest tests | Done | Ranking, prompt building, banned words, link counting, plus WCAG numbers, price, length and the disabled C2C track. No network and no API calls. |
| 9 | LESSONS.md | Done | Lessons on decorative images and "dated" instead of "compliance date", on the broken `/audits` link, and on exact axe counts. |
| 10 | DECISIONS.md | Done | First-person emails that mention the company; plain text; short links on our own domain; human in the loop. Also decisions on templates, ranking, the postal address, counts, the subject line and clinic deadlines. |
| 11 | Sample email in the prompt | Done | The sample is part of the Direct template, marked "do not copy — write for this site and these findings". The clip sentence is left out when no video is provided. |

### Final fixes

| # | Fix | Status | Notes |
|---|---|---|---|
| 1 | No exact issue counts | Done | The model receives "several" / "a few" / "one" instead of a number. The code flags phrases like "seven links" or "33 images" with "!!". "3 key pages" in the offer is not flagged. Covered by tests. |
| 2 | Organization name in the subject | Done | For Direct, the code builds the subject, not the model: "A quick accessibility note on the City of X homepage". For other Tracks the model writes the subject and the code checks that the name is in it. |
| 3 | `--employees` for clinics | Done | 15+ → May 11, 2027, under-15 → May 11, 2028, with the words "compliance date". Without the parameter there is no date, and the checklist gets a reminder. |
| 4 | Hire-W2 signature | Confirmed | No change: personal, without OSIVEX. |
| 5 | LESSONS.md and DECISIONS.md | Done | Lesson on "seven links"; decision that the postal address is required before the first real send. |
| 6 | Rest of Stage 1 | Moved | Key pages, filtering threshold and 5 real drafts go into a separate `stage-1b` branch after the merge. |

Also: CLAUDE.md now has the rule "each stage in its own `stage-N-…` branch, no direct commits to main, push and a Pull Request at the end, update LESSONS.md and DECISIONS.md after each stage", and the rule that everything stored in the repository is written in English. The code checks every finished draft on its own: banned words, extra links, WCAG numbers, exact counts, price, length and the organization name in the subject. If something is wrong, an item marked "!!" appears at the top of the checklist.

## 2. Tests

52 pytest tests: **52 passed, 0 failed.**

## 3. New draft for W3C BAD

Run with `--org "City of CityLights" --track Direct --segment City --population 50k+`. All code checks passed; no "!!" items.

```
SUBJECT: A quick accessibility note on the City of CityLights homepage

Hello,

I run OSIVEX, a small accessibility testing firm in Boca Raton. While testing your homepage with a screen reader, I noticed several navigation links announced only as "link", so a blind resident can't tell where they lead. A dropdown also has no label.

The DOJ's ADA Title II web rule has a compliance date of April 26, 2027 for public entities serving 50,000 or more people. As a DHS-certified Trusted Tester with Section 508 testing experience on federal government projects, I'd be glad to check 3 key pages for free and send a short written summary. Here's a sample: https://osivex.com/sample

Would that be useful?

Art Kislakov, DHS-Certified Trusted Tester
OSIVEX | Website Accessibility Audits
https://osivex.com/audits
Boca Raton, FL
Not the right person? Just reply "stop" and I won't follow up.

---- VERIFY IN ANDI BEFORE SENDING (not part of email) ----
[ ] Links must have discernible text (WCAG 2.4.4, 4.1.2, x7) — selector: #home > a[onfocus="blur();"]
[ ] Select element must have an accessible name (WCAG 4.1.2, x1) — selector: select
[ ] Elements must meet minimum color contrast ratio thresholds (WCAG 1.4.3, x2) — selector: tr[height="25px"]:nth-child(2) > td[bgcolor="#A9B8BF"][width="150px"] > font[color="#41545D"][size="2"] > b
[ ] Remove any finding you could not confirm in ANDI; if none is confirmed, skip this target
[ ] Contact email published by the organization itself (not guessed); source URL saved
[ ] Record 20-40s VoiceOver video, upload (Drive/Loom), add link
```

## 4. To check or decide

- [ ] **`osivex.com/audits` redirect.** The URL currently returns a 404. It needs a redirect to the Accessibility Audits & Remediation page. `osivex.com/sample` already works and leads to `/sample-report/`.
- [ ] **Postal address in the signature** (CAN-SPAM): a P.O. Box or virtual address. Required **before the first real send**.
- [ ] **Push and Pull Request:** done by Art. This file is the PR description.
- [ ] **After the merge:** a `stage-1b` branch for key pages (contact, forms), the filtering threshold and 5 drafts for real targets, verified in ANDI.

## 5. Changed files

- BRIEF.md
- CLAUDE.md
- LESSONS.md
- DECISIONS.md (new)
- docs/stage-1-summary.md (new)
- osivex/checker.py
- osivex/writer.py
- run.py
- requirements.txt
- .env.example
- tests/__init__.py (new)
- tests/test_checker.py (new)
- tests/test_writer.py (new)

`.env` (not tracked by git) was also updated with the new short URLs.
