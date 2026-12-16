# LESSONS

Lessons learned from OSIVEX Agent runs. Newest first.

## 2026-12-15 — Stage 8: "kept out of git" leaked through the side doors

**What happened:** the rule was clear (real organizations' results stay in `out/`), and
the eval data was anonymized (city-a/b/c, counts only). Still, the privacy scan found
real outreach targets in a test fixture with their real statuses (`Sent`, `Drafted`),
a stage summary listing real cities with their platform and overlay vendor and the
"next batch", real job postings in another summary, and synthetic test domains on real
TLDs (`.org`, `.us`, `.gov`) that someone may own. None of it was an audit, and no
secret was ever committed, but each was one copy-paste away from a real name.

**What we did:** synthetic names and `.example` domains in tests and evals (with
proof that nothing else changed: 937 tests, identical offline eval output, `--report`
regenerating docs/evals.md byte for byte), counts instead of names in the summaries,
and a scan of all 130 commits on main.

**Lesson:** real data enters through the convenient places: a quick test written
from the real sheet, or a run log pasted into a summary. Write fixtures with `.example`
and invented names from the start. Write summaries as counts. Scan the history, not
only the tree, before the repository is shown to anyone.

## 2026-12-15 — Stage 8: zsh does not split a variable into words

**What happened:** `perl -pi -e … $FILES` did nothing: zsh passed the whole list of
files as one argument ("Can't open docs/evals.md\nevals/…"), unlike bash.

**What we did:** piped the file list through `xargs`, then checked the result with the
same `git grep`, which came back empty.

**Lesson:** after a bulk edit, check its result with the search that found the
targets, not only the exit code.

## 2026-12-15 — Stage 7: "in the posting" is not "in the profile"

**What happened:** the first fact check allowed any term found in the profile or in the
posting. That stops invented tools, but a reason could still credit Art with a skill
the posting asks for ("Postman matches the profile") and pass. With a short profile
the model also listed skills Art has (Selenium, Playwright) as missing, because they
were not in the facts.

**What we did:** Art gave the full, confirmed profile. The check now reads clause by
clause: a skill outside the profile may appear only in a clause that calls it a gap,
and a gap clause may not name a profile skill. Two false alarms on real replies were
fixed the same day: the 300-character cap was too tight for a longer profile, and
"Oracle SQL Developer or TOAD, none of which…" read as "lacks SQL".

**Lesson:** a fact check must know *whose* fact it is, not only that the word exists
somewhere. And run every new check against real model replies before trusting it:
both false alarms only showed up there.

## 2026-12-15 — Stage 7: a job board token can belong to another company

**What happened:** while checking boards, `api.ashbyhq.com/posting-api/job-board/fable`
answered 200 with five jobs. The postings were for Fable Security, not Fable the
accessibility company (whose careers page is 404).

**What we did:** every board in `config/job_sources.toml` was checked against the
company name the board itself returns before it was added; `fable` was left out.

**Lesson:** "the URL works" is not verification. Check that the data names the
organization, the same rule the org finder applies to websites.

## 2026-12-15 — Stage 7: "contract" in a posting is usually not contract work

**What happened:** a real subcontractor posting says "contingent upon contract award" and
has the federal EEO line "The contractor will not discharge…". A plain search for
"contract" marked W2 jobs as contract work.

**What we did:** the type rules look for contract *employment* phrases ("contract
role", "6-month contract", "1099", "corp-to-corp") and both real phrases are test
cases that must stay "not stated".

**Lesson:** build the text rules from real postings, and keep the false positives as
tests.

## 2026-12-15 — Stage 7: the profile file is not the list of facts

**What happened:** the first fact check counted anything in `config/profile.toml` as
known. Its comments and patterns mention "Secret, Top Secret" and other words Art
does not claim, so an invented "holds Top Secret" passed the test.

**What we did:** only the `facts` list (and the job text) count as known.

**Lesson:** what the model may say about a person must come from an explicit list, not
from a file that also holds configuration.

## 2026-12-15 — The sheet grid has a width; the fake sheet did not

**What happened:** the first real `--find-orgs` stopped with "Sheets API error 400"
before writing anything. The Organizations tab was exactly 30 columns wide (the old
header filled it) and the four new columns fell in 31–34. A Google Sheet has a fixed
grid size and the API rejects a write past it. The dry run could not show this: it
opens the sheet read-only and never writes headers. All 743 tests passed because the
test fake sheet grew to any width.

**What we did:** `SheetsStore.load()` reads each tab's `columnCount` and widens the
grid with `appendDimension` before writing new header columns. The fake sheet now
has a grid width and answers 400 past it, like the real API; without the fix nine
tests fail.

**Lesson:** a fake must keep the real service's limits that the code can hit, not
only its happy path. A read-only dry run checks the data, not the first write; the
first write after a schema change still needs someone watching it.

## 2026-12-14 — One site's redirect broke the next site's check

**What happened:** the first `--find-orgs --dry-run` on the real sheet marked three
city sites as `load_failed`: "navigation interrupted by another navigation to
https://www.<another city>.gov/Home". The finder's browser used one tab for
all sites; a slow site's late JavaScript redirect fired while the next site was
loading. Three real city sites would have gone to manual review for nothing.

**What we did:** the org finder opens a fresh tab for every site
(`PlaywrightFetcher(fresh_page=True)`). Two of the three then verified;
the third turned out to be a real block ("Access Denied") and stays manual. The
contact finder keeps one tab per target (all its pages are on one site).

**Lesson:** run a new browser step on many real sites before trusting it; tests with
fake pages cannot show interference between pages. The dry run Art asked for paid
for itself.

## 2026-12-14 — An authoritative list still points at the wrong site

**What happened:** while building the HRSA extract, the most common "Site Web Address"
of one health center was the county health department's site
(`duval.floridahealth.gov`): its sites sit in health department buildings. Some
fields held junk (`unkn`, `n`).

**What we did:** up to three site roots per organization, most used first; hosts
without a dot are dropped; verification decides which one names the organization.

**Lesson:** "authoritative source" means the organization exists and the source
published that URL, not that the URL is right. The page check stays even for
government data.

## 2026-12-14 — The rule checks passed drafts a person would not send

**What happened:** the first 12 eval drafts were rated by hand: 3 of 4 Partner emails
"would not send", because they called the client's site the agency's own ("your
homepage"); all 4 Hire emails claimed NVDA, which Art does not use. The code checks
passed or failed them only on length and WCAG numbers: none of these problems was a
rule. A clinic with fewer than 15 employees also got a compliance date for a rule that
may not apply to it.

**Lesson:** rule checks only see what someone wrote a rule for; a human pass on a fixed
set finds the rest. Each problem from the review became a prompt change *and* a code
check, and the new checks were run on the old drafts to show they catch it. Claims
about the sender (tools, size) and about the law are facts, not style: they come from
known inputs or stay out.

## 2026-12-14 — axe found nothing on a site with two serious barriers

**What happened:** on one city site axe reported 0 issues on 3 pages; a manual pass
found 8, two serious (a mega menu that sends Tab out of the page, an image link named
"undefined"). Overall recall was about one in five on the cities and on W3C BAD, while
every axe finding the tester could judge was real.

**Lesson:** "axe is clean" says nothing about a site. The threshold that skips a site
without findings skips sites a manual tester would contact; platform-level keyboard
defects (the same CMS menu on two cities) are a better lead (docs/backlog.md).

## 2026-12-14 — Personal data in an eval file

**What happened:** the eval drafts were saved with the real signature, so the postal
address from `.env` went into a commit (on the unpushed branch).

**Lesson:** anything an eval saves into git is built from placeholders, including the
parts the code adds after the model (signature). The draft eval now signs with a
placeholder address.

## 2026-12-10 — One fix quietly undid another rule's protection

**What happened:** in Stage 4 the finder reported the W3C BAD demo as "not found"
(the model saw the addresses belong to W3C). The later "open department pages before
settling for a general address" change sent it on to "Contacting WAI", where it
picked `wai-site-comments@w3.org`. The code accepted it: the address was on a fetched
page, and nothing checked whose it was. The protection had been the model's judgement,
not a rule.

**What we did:** an ownership rule in code (an address on another domain needs the
organization's own page to list it as a contact; a hosting site's own addresses are
refused), and an eval set that replays whole recorded searches on saved pages, so the
next prompt or rule change is tested against this case and the three cities that
worked. Lesson: when a behaviour matters, put it in code and in a regression case;
"the model handled it" is not a guarantee after the next prompt change.

## 2026-12-10 — A demo row in the real sheet reached the scheduled run

**What happened:** the W3C BAD demo row ("City of CityLights") was in the real tracker
from the Gmail tests. The first `--daily` run treated it like any other row: checked,
searched for a contact, and could draft to the address it found.

**What we did:** a `Test` status the scheduled run, follow-ups and Gmail skip, plus a
guard on the demo URL itself. Lesson: anything used for testing in a production sheet
needs a mark the automation respects, before the automation is switched on.

## 2026-12-10 — A test passed on the Mac and failed on GitHub Actions

**What happened:** the first CI run failed one test. `get_credentials()` picks its
error message from `GITHUB_ACTIONS` (and the browser decision from `CI`), and GitHub
sets both. The test expected the local message; on the runner the code took the cloud
branch. The suite was checked in a clean clone before, but that clone still ran on
the Mac, without those variables.

**What we did:** an autouse fixture in `tests/conftest.py` clears `CI` and
`GITHUB_ACTIONS` for every test; tests of the cloud behaviour set them explicitly
(one new test for the cloud sign-in message, one for the plain local error line).
The suite now also runs with `CI=true GITHUB_ACTIONS=true` before a push. Lesson: a
"clean" check must also reproduce the CI environment variables, not only the files.

## 2026-12-10 — An empty GitHub Variable is not "unset"

**What happened:** the workflow passes optional tuning values as
`OSIVEX_MODEL: ${{ vars.OSIVEX_MODEL }}`. When the Variable does not exist, the
variable is set to an empty string, and `os.getenv("OSIVEX_MODEL", default)` returns
that empty string, not the default: the Writer would have called the API with an
empty model name. Found while writing the workflow, before any run.

**What we did:** every `os.getenv(name, default)` became `os.getenv(name) or default`.
Lesson: in CI, "not configured" usually arrives as an empty string.

## 2026-12-10 — Gmail cannot tell a deleted draft from a sent one

**What happened:** the plan was "if the follow-up draft is gone, Art sent it". With
`gmail.compose` the only signal is a 404 on the draft, and that is also what a
deleted draft returns. Reading Sent mail to tell them apart would need a wider scope.

**What we did:** a 404 counts as sent; Art sets Closed when he deleted a follow-up on
purpose (README, Follow-ups). Lesson: when a narrow permission makes two states look
the same, give the human a one-step way to say which one it was.

## 2026-12-10 — The follow-up clock would have started at the wrong moment

**What happened:** the first design timed the second follow-up from when the first
follow-up was drafted. If Art sends a draft three days late, the next one would come
two business days after it, not five.

**What we did:** a `follow_up_sent_at` column, stamped when the agent first sees the
draft gone from Drafts; the timing starts there, like `sent_at` for the first email.
Lesson: time a reminder from the event the recipient saw, not from our own work.

## 2026-12-10 — "The cloud has no out/" changes what must be stored

**What happened:** follow-ups need the first email's subject, and the first draft's
thread id, but both lived only in `out/<org>/`. A fresh runner would have nothing.
Same for the video link of `Needs video` rows.

**What we did:** `subject`, `gmail_thread_id`, `gmail_message_id` and `video` are
tracker columns now; `--sync-tracker` back-fills them from `out/` on the Mac. Lesson:
before moving a job to a stateless runner, list every file a later run reads.

## 2026-12-10 — A new method name collided with a test store's attribute

**What happened:** adding `rows()` and `events()` to the tracker base class would have
silently been shadowed by `MemoryStore.rows` / `.events` (lists the tests edit to
simulate Art). The tests would still pass while the method was never called.

**What we did:** named them `all_rows()` / `all_events()`. Lesson: grep for the name
in subclasses and tests before adding a method to a base class.

## 2026-12-10 — GitHub's free minutes are now a dollar amount

**What happened:** many pages still say "2,000 minutes a month" for private
repositories on GitHub Free. The current billing docs give $12 of compute a month
instead; at $0.006 a minute for the standard Linux runner that is still about 2,000
minutes, but larger runners or macOS would use it much faster.

**What we did:** the estimate (250–350 minutes a month plus CI) uses the dollar
figure and the Linux rate; the workflows use `ubuntu-latest` only.

## 2026-12-09 — The fake model shared one list with the code under test

**What happened:** six finder tests failed with `'SimpleNamespace' object is not
subscriptable`. The fake model stored the `messages` list it was given, and the loop
kept appending to that same list, so "the tool results sent in request 2" were really
the last message of the whole conversation.

**What we did:** the fake model now stores a copy of `messages` per request. Lesson:
a recording fake must snapshot mutable arguments, or the test reads the future.

## 2026-12-09 — The finder settled for info@ with pages to spare

**What happened:** in the first real `--find-contacts` run (3 city sites, 3 found), one
search stopped at a general customer-service address after 3 of 8 pages. The staff
directory listed an IT department and a Town Clerk, but only as links to department
pages with no address on the directory itself; the model searched for them on the
directory page and then gave up instead of opening the department page.

**What we did:** a prompt line to open linked department pages first, plus a code
backstop that sends a general address back once while such pages are unopened and
the limits leave room. The re-run found the town clerk by name on the clerk's
department page; the prompt line alone was enough there. We added the role hit rate as
a second metric. Lesson: the hit rate alone hides quality.

## 2026-12-09 — The agent's own value looked like a hand-typed one

**What happened:** to re-run the finder on that city, the tracker already held the
general address the agent had filled; the "never overwrite Art's value" rule could not
tell the two apart, so the re-search would have been skipped.

**What we did:** `--refind` treats a tracker email as the agent's own only while it
equals the earlier `contact.json` result, and replaces only cells still holding that
value. Lesson: when an agent writes into a human-owned store, keep a record of what it
wrote, so "mine or theirs" can be decided later.

## 2026-12-09 — The token budget planned in Stage 1c was too small

**What happened:** the planned limit was 30 000 tokens per target. The first real
search that took 6 steps used about 59 000: each turn re-sends the whole conversation,
so tokens grow with the square of the steps, not linearly.

**What we did:** the budget counts the real billed sum and is 150 000 per target
(about $0.015 on Haiku), with automatic prompt caching on. Lesson: estimate agent
token use from the conversation's growth, not from one turn.

## 2026-12-09 — A city's address on a second domain

**What happened:** one city's clerk address was on a different domain from its website
(an older short domain of the same city). A strict "same domain as the site" rule
would have rejected a correct, published address.

**What we did:** the address is accepted (it is on the city's own page) and flagged in
VERIFY and the console: "address is on another domain; check it belongs to the
organization". Lesson: the source page is the proof; the address's domain is a hint.
(Stage 5b keeps this case and adds the check of whose address it is: see 2026-12-10.)

## 2026-12-08 — The Writer spent its whole token budget thinking

**What happened:** the first Stage 3 run on the test row failed with "Model did not
return JSON". A debug call showed `stop_reason=max_tokens` with only a thinking block:
on `claude-sonnet-5-5` thinking is on by default at effort `high`, and `max_tokens=2000`
was used up before any text. Earlier runs had passed by luck.

**What we did:** `effort` set to `low` (`OSIVEX_EFFORT`), `max_tokens` raised to
16000, and a reply cut off at `max_tokens` now raises a clear error naming the cause.
The same call then finished with 326 output tokens. Lesson: on current models a
max_tokens limit has to leave room for thinking; check `stop_reason` before parsing.

## 2026-12-08 — A console filter made a good draft look broken

**What happened:** during the first real Gmail run I filtered the console output with
`grep -v "key page"` to hide the per-page lines. The draft's offer paragraph ("check 3
key pages for free ... Sample: osivex.com/sample") matched too and disappeared, so I
reported that the Writer had dropped the offer and the sample link. The saved
`draft.txt` and `email.json` were correct.

**What we did:** checked the saved files, corrected the report to Art, and still added
what the false alarm showed was missing: `review_draft` now flags (with `!!`) a
Direct / Partner draft without the free 3-page offer or the sample link, and extra
empty lines. Lesson: judge output from the saved file, not from a filtered view of the
console; and a rule that matters ("one soft offer") deserves a code check, not only a
prompt instruction.

## 2026-12-08 — `contact` sounded like an address but was a first name

**What happened:** the Stage 3 brief said "recipient: the contact from the tracker".
Reading the code before planning showed that `contact` had only ever been the first
name for "Hi Maria,". Building To from it would have meant either a broken header or,
worse, the temptation to make an address out of a name and a domain (rule 5).

**What we did:** stopped and asked before writing code; added `email` and
`email_source` as separate columns, with the address used only together with the
page it was published on. Lesson: check what a field actually holds before giving it a
new job, and name fields after their content.

## 2026-12-08 — A "compose" scope can also send

**What happened:** the plan was to rely on a create-only Gmail scope. No such scope
exists for editable drafts: `gmail.compose` covers drafts and sending alike.

**What we did:** the guard moved into our code (an allow-list of three requests, a
test that fails on any send call, endpoint, SMTP or wider scope, and no wrapper for
sending at all). Lesson: an OAuth scope is a permission, not a policy; when a hard rule
is narrower than any available scope, enforce it in code and test the enforcement.

## 2026-12-08 — "Works for me" because my shell had sourced .env

**What happened:** after the first real sync, Art ran `.venv/bin/python run.py
--sync-tracker` from IntelliJ's terminal and got `Tracker skipped: OSIVEX_SHEET_ID not
set`. `.env` was intact. The code never read `.env`: every run in this stage had been
started with `set -a && source .env`, as the README said, so the gap stayed hidden.

**What we did:** `osivex/env.py` loads the project-root `.env` at the start of
`run.py` and `python -m osivex.google_auth`, from any working directory; non-empty
variables already in the environment win (CI secrets), empty ones are filled. A test
runs `run.main()` from another directory with the variable unset. Lesson: verify a
change the way the user will run it (a fresh terminal, no prepared environment), not
only in the shell that built it.

## 2026-12-08 — A sheet id copied from the address bar came with `https:`

**What happened:** the first real setup had `OSIVEX_SHEET_ID=https:<id>`, a copy-paste
leftover. The Sheets API would have answered 404 "not found", which points at the
wrong cause (sharing, wrong account).

**What we did:** checked the format without printing the value (length, character
classes, position of the colon), removed the prefix, and made `open_tracker()` reject
a value that is not 25-60 letters, digits, `-` or `_` with a message saying which part
of the URL to copy. Lesson: validate configuration at the edge and say exactly what is
wrong, without echoing secrets.

## 2026-12-08 — Check the org policy before picking an auth method

**What happened:** the Stage 2 plan used a service-account JSON key. Our Google
Workspace policy blocks service-account key creation, so the plan had to change to
OAuth before any code was written.

**What we did:** OAuth Desktop-app client, Internal consent screen, token cached in
`secrets/` and refreshed automatically. Lesson: for anything touching Google
Workspace, check the admin policies first; and when a security control blocks a plan,
change the plan, not the control. It also turned out simpler: one login now covers
Sheets and, in Stage 3, Gmail.

## 2026-12-08 — Replaying history must not look like new work

**What happened:** while writing `--sync-tracker`, replaying a target's runs in order
(failed, then ok) produced cell updates that cancelled out, but `updated_at` still
changed, so every sync would have touched every row.

**What we did:** the store drops queued changes that end up equal to what is already
in the sheet, and only then sets `updated_at`. A test runs the sync twice and expects
"0 new, 0 changed, 0 events". Lesson: an idempotent command needs a test that runs it
twice.

## 2026-12-07 — First real batch: a block page looks like a clean website

**What happened:** on five Florida city websites, city A served an
"Access Denied" page and Playwright reported no error. axe scanned the block page,
found only a missing `lang` attribute (on the block page itself) and the verdict was
"No high-impact issues found". On city B the two key pages were
Cloudflare challenges and were counted as clean pages. Both SKIPs looked normal in
the summary. We only noticed because city A had one page checked and a page title of
"Access Denied" in findings.json.

**What we did:** every page goes through `detect_block` (status, title, challenge
markers); a blocked homepage is `needs_manual` and goes to `out/manual-queue.csv`;
a SKIP with blocked key pages is `needs_manual` too. Lesson: "no errors" is not
"checked". Look at what the tool actually saw (page titles) before trusting a verdict,
and make results we cannot trust say so loudly.

## 2026-12-07 — An honest User-Agent gets blocked more often, and that is fine

**What happened:** after switching to Chromium's own User-Agent plus
`OSIVEX-a11y-check`, city B blocked even the homepage (in the first
run, with a desktop-Chrome User-Agent, only key pages were blocked). It may also be
Cloudflare remembering the earlier visit; we cannot tell which, and we will not test
evasions to find out.

**What we did:** nothing in code; this is the expected cost of being honest. Blocked
sites are reviewed by hand in ANDI. Lesson: track the share of `needs_manual` per
batch; if it grows large, the answer is better targeting (or asking the site owner),
never a disguise.

## 2026-12-07 — "Silently ignored" was actually "whole row rejected"

**What happened:** the Stage 1c backlog said an invalid population was silently
ignored. Reading the code showed the opposite: `Target.validate()` rejected the whole
row, so a raw number like `80380` would have lost the target. The batch on Dec 7 only
worked because the values were converted by hand before writing targets.csv.

**What we did:** numbers are converted (and logged), other values warn and continue.
Lesson: describe a bug from the code, not from memory of how it probably works.

## 2026-12-07 — Tests wrote to the real out/ folder

**What happened:** a batch test without an explicit run log wrote five lines of test
data into the real `out/run-log.jsonl`. Harmless this time (deleted, nothing real
was there), but `--resume` reads that file, and `out/` holds real organizations' data.

**What we did:** `tests/conftest.py` redirects `out/` to a temporary folder for every
test. Lesson: any module default that points at a real folder needs a test fixture
that points it elsewhere, from day one.

## 2026-12-04 — Stage 1b: summing counts across pages inflates them

**What happened:** the first version of the multi-page merge simply added up the
nodes from every page. Headers and footers repeat on every page, so one unnamed
footer icon became three "occurrences", enough to push a weak site over the
10-occurrence threshold.

**What we did:** identical elements (same selector and HTML) are counted once and
their other pages are listed in `also_on`. A test covers it.

## 2026-12-04 — Key-page discovery: image links and sub-sites

**What happened:** on W3C BAD no key pages were found at first. The navigation is
made of images with no text (the very problem we look for), and the best keyword
match was a general W3C "contacts" page outside the demo.

**What we did:** image links fall back to the image's `alt`; if the homepage lives in
a sub-folder, only pages inside that folder count; "survey" and "ticket(s)" were
added to the keywords. Lesson: test discovery on the inaccessible sites we target,
not on clean ones: their links are often the hardest to read.

## 2026-12-03 — Exact axe counts in an email are risky

**What happened:** a draft said "I found seven links announced only as "link"". Three
of those seven were "more" arrows, so the number was unverified and easy to dispute —
and a single inaccuracy undermines trust in the whole email.

**What we did:** the model no longer receives exact counts, only "several" / "a few" /
"one". The code checks every draft and flags phrases like "seven links" or "33 images"
with "!!". An exact number may be added by hand only if it was confirmed in ANDI.

## 2026-12-03 — Stage 1: the first draft was weak and got the deadline wording wrong

**What happened:** the first draft (Stage 0) opened with 33 images missing alt text,
and the examples were border corners — pure decoration. The deadline was phrased
incorrectly: "rule dated April 26, 2027". The rule is not *dated* that day; it is the
**compliance date**. The email also contained WCAG numbers and both dates at once
(2027 and 2028).

**What we did:** Checker filters out decorative images and ranks unnamed links,
unlabeled fields and buttons, and contrast first. Writer receives one ready-made
deadline sentence with the words "compliance date", chosen by `--population`; WCAG
numbers stay only in the VERIFY checklist. The code checks every draft (banned words,
links, WCAG numbers, price, 70–110 words).

## 2026-12-03 — The short link osivex.com/audits does not resolve

**What happened:** `osivex.com/sample` returns a 301 to `/sample-report/`, but
`osivex.com/audits` returns a 404.

**What to do:** before the first real send, set up a redirect on the site from
`/audits` to the Accessibility Audits & Remediation page. After every change, check
all links from the signature and `.env` with `curl -sI`.

## 2026-12-03 — axe puts decorative images at the top (fixed in Stage 1)

**What happened:** on W3C BAD the first `image-alt` examples were border corners
(`border_left_top.gif`, `border_top.gif`). These are decoration and only need
`alt=""`. That makes a weak example for an email: the recipient won't see a real
problem in it.

**What to do:** in Stage 1, improve ranking and example selection. Prefer meaningful
images (logo, linked images, banners with text) and skip likely decoration (borders,
dividers, spacers, very small images).

## 2026-12-03 — Writer crashed on a thinking block

**What happened:** `writer.py` read `msg.content[0].text`. The model's reply starts
with a thinking block (ThinkingBlock), which has no `.text`, so it raised an
`AttributeError`.

**What we did:** we take only the blocks with `type == "text"` from the reply and join
them. `max_tokens` was raised from 600 to 2000 so the thinking doesn't eat the space
needed for the email.
