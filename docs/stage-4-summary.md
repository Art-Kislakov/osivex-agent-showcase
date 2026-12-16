# Stage 4 — Summary (contact finder)

Branch `stage-4-contact-finder`. No email was sent. For a target with no email, a small
bounded agent looks for the best published contact on the organization's own website
and fills `email`, `email_source`, `contact` and `contact_role`. Art verifies every
address on its source page before sending.

Why this stage: drafts were ready, but most had an empty To. Finding the right person
on a city site by hand (ADA coordinator, IT, clerk) took longer than the rest of the
pipeline.

## 1. What changed

| # | Task | Status | Notes |
|---|---|---|---|
| 1 | Agent loop | Done | `osivex/finder.py`: manual Claude tool-use loop with four tools — `fetch_page`, `list_links` (same-site links, contact words first), `search_page`, `finish`. Strict tool schemas. No web search, no other domains, no address patterns. |
| 2 | Target roles | Done | ADA / 504 / accessibility coordinator → IT director / webmaster → communications / PIO → city clerk / practice manager → general info@. The role is returned and stored (`contact_role`). |
| 3 | Hard rule in code | Done | `contacts.verify_result`: an address is accepted only if it appears verbatim on a page fetched in this run, and `email_source` is that page; otherwise `contact_not_found`. Name kept only if it is on the same page; another domain flagged. |
| 4 | Same site only | Done | Host or subdomains, never a parent domain; the homepage's own redirect is followed; any other cross-site redirect is not read. Honest User-Agent and Stage 1c block detection (`osivex/fetcher.py`); a block stops further loads. |
| 5 | Limits | Done | 12 tool calls, 8 page loads, 150 000 tokens and 180 s per target, 1 500 000 tokens per run, the same call a third time = a loop. All `OSIVEX_FINDER_*` in `.env`. Any limit → `contact_not_found` with the reason. |
| 6 | Logging | Done | Every tool call → `contact_tool` line in `out/run-log.jsonl`; result → `contact` line (steps, pages, tokens). Full trace in `out/<org>/contact.json`. |
| 7 | Cost | Done | `claude-haiku-5-5`, effort low, prompt caching on; page cache per run; found contacts reused from `contact.json`; searches only targets worth contacting. |
| 8 | Hand values kept | Done | No search when an email is in targets.csv or the tracker; only empty cells filled. The Writer greets with the first name only. |
| 9 | Tracker | Done | New column `contact_role`; events `contact_found` / `contact_not_found`. A miss keeps the status; the reason gets `no contact found: <why>` (also in `--find-contacts` mode; a row Art owns keeps its reason). `--sync-tracker` reads `contact.json`. |
| 10 | CLI | Done | `--find-contacts` (search only: empty email, not `needs_manual`, retries earlier misses; no check, no draft, no Gmail) and `--no-contacts`. `--check-only` never searches. |
| 11 | Hit rate and role hit rate | Done | Run summary: `Contacts: found X of Y searched (Z% hit rate); N of X found are priority roles (ADA/504, IT, communications, clerk) — R% role hit rate; tokens … (~$…)`, plus why other targets were not searched. |
| 12a | Department pages before info@ (Art's request after the first run) | Done | Prompt: open linked ADA / IT / communications / clerk pages before settling for a general address. In code: a general-address `finish` is sent back once while such same-site links are unopened and the page and step limits leave room; the second one stands. |
| 12b | `--refind` | Done | `--find-contacts --refind` searches again where the finder found a contact. The tracker email counts as the agent's own only while it equals the earlier result; those cells are replaced, anything Art changed stays; a new miss keeps the earlier contact. |
| 12 | Tests | Done | 429 passed (369 before). `test_contacts.py` (rules), `test_finder.py` (scripted fake model, fake pages), `test_contact_step.py` (pipeline, tracker, `--find-contacts`, sync). No network, no API. |
| 13 | Docs | Done | README (Contact finder section), DECISIONS.md, LESSONS.md, `docs/failure-handling.md` (limits now real, finder failure modes), `docs/backlog.md`, CLAUDE.md layout, `.env.example`. |

The tests Art asked for, all with the fake model: found on a staff page, found only
info@, invented address rejected (and an invented source page), cross-domain link
blocked (and a cross-site redirect), step limit hit, blocked site skipped (homepage
block: no model call; block mid-search: no more loads; `needs_manual` in
`--find-contacts`), value typed by hand kept (targets.csv, tracker email, tracker
contact name).

## 2. Real-data check

2026-12-09, `--find-contacts`, no Gmail. Real organizations are not named here
(`out/` holds the details; it is git-ignored).

| Target | Result | Role | Steps / pages / tokens / time |
|---|---|---|---|
| W3C BAD demo ("City of CityLights") | not found — the model saw the page is a W3C demo and that its addresses belong to W3C | — | 1 / 1 / 4 042 / 11 s |
| City A (CivicPlus) | found, clerk's office address on the city's second domain (flagged) | City clerk | 6 / 5 / 58 591 / 20 s |
| City B (CivicPlus) | found, IT department address in a 97-address staff directory | IT | 3 / 3 / 19 074 / 15 s |
| City C (CivicPlus) | found, general customer-service address | General info | 5 / 3 / 26 899 / 17 s |
| Two cities whose last run was `needs_manual` | skipped, not searched | — | — |

**Hit rate: 3 of 3 real targets searched (100%). Role hit rate: 2 of 3 found are
priority roles (67%)** — City C was a general address. 104 564 tokens in total
(101 940 in / 2 624 out), about **$0.012** on Claude Haiku 5.5. Tracker: 3 rows
updated, 3 `contact_found` events.

**Re-run of City C after the department-page change** (`--find-contacts --refind`):
found the town clerk by name on the clerk's department page (6 tool calls, 5 pages,
54 039 tokens, 22 s, ~$0.006). The model opened the department pages on its own (new
prompt line); the code rule that sends a general address back was not needed this
time (it is covered by tests). The tracker cells the agent had filled were replaced
(1 row changed). **Role hit rate after the re-run: 3 of 3 (100%).**

Quality notes: no address was invented or taken from another site; every address was
checked against its source page in code. City B's choice was right by priority (the
directory also had the clerk's address). In the first run City C stopped at a general address with 5
pages unused, although the directory linked to department pages: fixed (items 12a,
12b) and re-run above.

**Human verification (Art, 2026-12-09): precision 3 of 3.** Each of the three
addresses (City A clerk, City B IT, City C town clerk after the re-run) was found on
its source page as published by the city: City A and City B in `mailto:` links, City C
in the page text together with the person's name and role.

| Metric | Value |
|---|---|
| Hit rate (found / searched) | 3 / 3 (100%) |
| Role hit rate (priority roles / found) | 3 / 3 (100%) after the City C re-run; 2 / 3 before |
| Human-verified precision (confirmed on source page / found) | 3 / 3 (100%) |

## 3. Not done in this stage

- A labelled finder eval (hit rate, role hit rate, precision, tokens) on more targets;
  three verified results are a start, not an eval.
- Do-not-contact list (rule 6) and per-mailbox send limits (rule 3): still in the
  backlog.
