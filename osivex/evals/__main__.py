"""python -m osivex.evals [--offline | --report | checker-run | checker-summarize |
finder --live | drafts --live]"""
from __future__ import annotations

import argparse
import sys

from osivex.evals import checker as ce
from osivex.evals import drafts as de
from osivex.evals import finder as fm
from osivex.evals import report


def offline() -> int:
    """Deterministic, no network, no API: what CI runs."""
    failed = 0
    rp = fm.replay_summary()
    print(f"finder replays: {rp['passed']}/{rp['replays']} pass")
    for line in rp["lines"]:
        if line.startswith("FAIL"):
            print("  " + line)
    failed += rp["passed"] != rp["replays"]
    d = de.summarize(de.load(), de.read_labels())
    print(f"drafts: {d['rule_pass']}/{d['drafts']} pass the rule checks")
    for i, ps in d["problems"].items():
        for p in ps:
            print(f"  {i}: {p}")
    if d["invalid_labels"]:
        print(f"  invalid draft verdicts: {d['invalid_labels']} (use {', '.join(de.VERDICTS)})")
        failed += 1
    bad = ce.GIT_ROOT / ce.BAD_ID / "labels.csv"
    if bad.exists():
        probs = ce.label_problems(ce.read_labels(bad))
        for p in probs:
            print(f"  w3c-bad labels: {p}")
        failed += bool(probs)
    print("ok" if not failed else "FAILED")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m osivex.evals", description=__doc__)
    ap.add_argument("command", nargs="?", choices=["checker-run", "checker-summarize",
                                                   "finder", "drafts"])
    ap.add_argument("--offline", action="store_true", help="CI evals (no network, no API)")
    ap.add_argument("--report", action="store_true", help="write docs/evals.md and README table")
    ap.add_argument("--live", action="store_true", help="finder / drafts: use the Claude API")
    ap.add_argument("--targets", default="targets.csv")
    ap.add_argument("--only", choices=["cities", "bad"], help="checker-run: one part only")
    a = ap.parse_args(argv)
    if a.command in ("checker-run", "finder", "drafts"):
        from osivex.env import load_env
        load_env()
    if a.command == "checker-run":
        from pathlib import Path
        if a.only != "bad":
            ce.run_cities(Path(a.targets), Path("out/manual-queue.csv"))
        if a.only != "cities":
            ce.run_bad()
        return 0
    if a.command == "checker-summarize":
        done = ce.summarize_cities()
        print(f"summaries written: {', '.join(done) or 'none'}")
        return 0
    if a.command in ("finder", "drafts"):
        if not a.live:
            ap.error(f"{a.command} needs --live (it calls the Claude API); "
                     f"the offline part is --offline")
        if a.command == "finder":
            fm.run_live()
        else:
            de.generate()
        return 0
    if a.report:
        report.write()
        print(f"written {report.DOC} and the README table")
        return 0
    if a.offline:
        return offline()
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
