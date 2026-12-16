# Stage 3 — Summary (Gmail drafts)

Branch `stage-3-gmail-drafts`. No email was sent. The agent creates and updates drafts
in Gmail Drafts of info@osivex.com; Art reviews, verifies in ANDI and sends by hand.

Why this stage: a finished draft lived in `out/<org>/draft.txt`, and Art had to copy
subject, body and signature into Gmail by hand for every target. Now the draft is
waiting in the right mailbox, linked from the tracker, and the agent still cannot send.

## 1. What changed

| # | Task | Status | Notes |
|---|---|---|---|
| 1 | Sign-in | Done | `gmail.compose` added to `google_auth.SCOPES`; one token for Sheets and Gmail (`secrets/token.json`), one extra consent. The signed-in mailbox is checked (`users.getProfile`); anything but info@osivex.com → no drafts. |
| 2 | Never send | Done | `osivex/gmail.py` allows exactly three requests (profile, create draft, update draft) and refuses everything else before the network. `tests/test_never_send.py` fails on any send call, send endpoint, SMTP or wider Gmail scope anywhere in the code. |
| 3 | Which targets | Done | Only tracker status `Drafted` (Direct / Partner with a video, Hire-1099). Never Hire-W2 (personal Gmail, by hand), Hire-C2C, `Needs video`, `needs_human`, or a row whose status Art owns (Ready to send, Sent, Replied, Follow-up, Closed, anything typed). |
| 4 | Recipient | Done | New `email` + `email_source` (targets.csv, `--email/--email-source`, tracker). To only with a published address and its source URL; otherwise no To, a VERIFY item and "no To" in the reason. `contact` stays the greeting name. |
| 5 | Message | Done | Plain text, From `Art Kislakov <info@osivex.com>`, subject / body / signature exactly as the Writer made them (`out/<org>/email.json`). VERIFY stays in draft.txt. |
| 6 | CAN-SPAM | Done | Address from `OSIVEX_POSTAL_ADDRESS`. Without a ZIP or P.O. Box in the signature the draft starts with `[NOT READY TO SEND: add postal address]` and the reason says so (also for a kept draft on later runs). |
| 7 | Idempotency | Done | `gmail_draft_id` + `gmail_draft_link` in the tracker and `out/<org>/gmail-draft.json`. Re-run keeps the draft (Art's edits are safe); `--regen` replaces its text, only with the tracker readable. A draft gone from Gmail is never recreated automatically. |
| 8 | Tracker | Done | Columns `email, email_source, gmail_draft_id, gmail_draft_link`; event `drafted_gmail`; `--sync-tracker` restores the Gmail columns from `out/`. |
| 9 | Limit | Done | `OSIVEX_GMAIL_DAILY_LIMIT` (default 5) new drafts per run; the rest are "deferred". `run.py --gmail-pending` makes owed drafts from `out/` without the checker or the Writer. |
| 10 | Failures | Done | `GMAIL` retry policy (429, 5xx, connection, Gmail's 403 rate limits). Failure → status stays `Drafted`, "Gmail draft failed: …" in the reason; 401/403 switch Gmail off for the run. Errors name Google's real cause (e.g. Gmail API disabled). `--no-gmail`; not configured → one line. |
| 11 | Writer checks (Art's request) | Done | `review_draft` flags a Direct / Partner draft without the free 3-page offer or the sample link, and extra empty lines or trailing spaces. |
| 12 | Writer fixes (found in the real run) | Done | `effort` low (`OSIVEX_EFFORT`) and `max_tokens` 16000: the model had spent all 2000 tokens thinking. With both a video and a deadline the email names one finding in one short sentence (agreed with Art): 132-136 words → 103-105. |
| 13 | Tests | Done | 369 passed (223 before). New: `test_gmail.py`, `test_gmail_drafts.py` (fake Gmail client), `test_never_send.py`, `test_recipient.py`, plus tracker and writer tests. No network, no Google, no Claude API. |
| 14 | Docs | Done | README (Gmail section), DECISIONS.md, LESSONS.md, `docs/backlog.md`, CLAUDE.md layout, `.env.example`. |

## 2. Real-data check

2026-12-08, with Art at the browser. Only the W3C BAD demo, on a separate test row
`W3C BAD Demo (Gmail test)`, with a placeholder video link and no recipient.

| Step | Result |
|---|---|
| Re-consent `python -m osivex.google_auth sheets gmail` | Token scopes `gmail.compose`, `spreadsheets`; file mode 0600 |
| Full run, row `City of CityLights` | Draft written; Gmail **not touched**: the row's status is `closed` (Art's). Status unchanged |
| Full run, test row | Writer failed: reply cut off by thinking (`stop_reason=max_tokens`) → fixed (item 12) |
| Full run, test row | `needs_human`: 138 words → one finding when video + deadline (item 12) |
| Full run, test row | `ok`, 103 words; Gmail `403 SERVICE_DISABLED` → Art enabled the Gmail API |
| `--gmail-pending` | `Gmail: connected to info@osivex.com`; 1 draft created; tracker `Drafted`, id + link, reason with NOT READY and no To; City of CityLights skipped (`closed`) |
| Full run again | Draft kept, no duplicate; the reason lost the NOT READY note → fixed, repaired with `--gmail-pending` (draft kept, reason restored) |
| Full run with `--regen` | Same draft id, new message id and link; reason "Gmail draft replaced (--regen) — NOT READY … — no To"; 105 words, no `!!` items |

Art to confirm in Gmail: exactly one draft, From info@osivex.com, empty To, first
line `[NOT READY TO SEND: add postal address]`, the tracker link opens it. Delete
the test draft afterwards (and the test row if not wanted).

## 3. Not done in this stage

- Do-not-contact list (rule 6) and per-mailbox daily send counts (rule 3): see
  `docs/backlog.md`. Reading "stop" replies needs a wider scope than `gmail.compose`.
- The postal address itself: until `OSIVEX_POSTAL_ADDRESS` is set no draft is ready
  to send (rule 7).
