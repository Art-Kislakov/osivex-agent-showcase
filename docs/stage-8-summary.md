# Stage 8 — Summary (portfolio polish)

Branch `stage-8-final`. No email was sent, nothing was written to the tracker, and no
code path changed apart from one message string. The repository is now ready to be
shown: a README for reviewers, personal and business details generalized, real
organization names out of the current tree, and a privacy scan of the full history.

## 1. What changed

| # | Task | Status | Notes |
|---|---|---|---|
| 1 | README for reviewers | Done | What it does, human-in-the-loop design, mermaid architecture, safety (drafts only, the four-request Gmail client, `tests/test_never_send.py`, prompt-injection defenses, secrets), evals with the real numbers and what they mean, stack, how to run, layout. 593 → about 220 lines; test count corrected to 937 |
| 2 | docs/operations.md | Done | Every operational section moved unchanged: commands and options, tracker, Gmail drafts, org / job / contact finder, follow-ups, cloud schedule, secrets, the full test list. `daily.yml` and the sign-in message point there |
| 3 | BRIEF.md | Done | All 14 items: author named once, signatures as `<name>`, no city, employer, clearance, revenue goal, entity filing plan, competitors, internal infrastructure or setup checklist; roadmap up to date |
| 4 | CLAUDE.md | Done | Rule 12: "no employer-owned equipment or licenses"; layout lists README and docs/operations.md |
| 5 | Real names out of the tree | Done | `tests/test_org_finder.py` uses five synthetic cities, and the other tests and docstrings that used a target's name as an example use synthetic ones; Stage 6 summary shows counts, not cities; Stage 7 summary shows no company or job titles from the runs; LESSONS, backlog and failure handling use generic examples |
| 6 | `.example` domains | Done | Seven synthetic domains on real TLDs renamed in evals and tests. The results did not change: 937 tests pass, the offline eval output is identical, the 23 replays pass, and `--report` regenerates docs/evals.md byte for byte |
| 7 | Branches | Done | 11 merged stage branches deleted (`-d`), `backup/stage-evals-before-rewrite` deleted (`-D`; its tree was identical to the merged `stage-evals`). Left: `main`, `stage-8-final` |
| 8 | Docs | Done | This summary, DECISIONS, LESSONS |

## 2. Privacy scan (2026-12-15, report only, history not rewritten)

Scope: every tracked file and the full patch log of all 130 commits on `main`, plus
commit messages and author emails.

| Check | Result |
|---|---|
| API keys, OAuth tokens, client secrets, sheet ids | None in the tree or the history (only the test sentinel `sk-ant-SENTINEL-KEY-123`) |
| `.env`, `secrets/`, `out/`, `targets.csv` | Never committed (paths of every commit checked; no deleted files in history) |
| Commit author emails | GitHub noreply and noreply@anthropic.com only |
| Email addresses | info@osivex.com is the only real one; the rest are synthetic or the W3C demo's public addresses; the history has none the tree does not |
| Phone numbers | Fictional 555-01xx only |
| Postal address | None real; placeholders (`P.O. Box 0000`, `P.O. Box 1234`) only |
| Audits of real organizations (rule 8) | None: checker eval data is counts only, the id ↔ city map stays in `out/` |
| Real organization names | Removed from the current tree where they named outreach targets or runs (row 5 above). Still in old commits (history kept). Kept on purpose: `data/fl/` and its fixtures (public source data), the job board list (`config/job_sources.toml`), and a few public city names used as plain string examples in tests (`City of Jupiter`, `Town of Palm Beach`, cities in the priority-order tests). No outreach target is named anywhere in the tree |
| Personal details | `config/profile.toml` stays as it is in the working repository (this copy ships a fake example); the author's name and city remain in the signature code and the eval drafts |

## 3. For Art

- Push `stage-8-final` and open the PR from `out/pr-stage-8.md`.
- If the repository goes public: the old commits still hold the real city names from
  the earlier tests and summaries (no audits, no secrets). Rewriting history is a
  separate, irreversible decision.
- Before the first real send: the postal address in the signature (rule 7), as before.
