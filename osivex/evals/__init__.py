"""Quality evaluations: checker vs manual testing, the contact finder, email drafts.

`python -m osivex.evals --help`. Offline parts (finder replays, rule checks on saved
drafts, label-file sanity) run in CI; parts that need the network, the Claude API or
Art's manual labels run on demand. `--report` writes docs/evals.md and the README
table. Method and limits: docs/evals.md.
"""
